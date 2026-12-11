"""Shared input, filtering and reporting utilities. All signals are complex IQ."""
import argparse
from pathlib import Path
import numpy as np
from scipy.ndimage import gaussian_filter1d


def load(path):
    x = np.load(path, allow_pickle=False)
    if x.ndim != 1 or not np.iscomplexobj(x) or not np.isfinite(x).all():
        raise ValueError(f'{path}: expected finite one-dimensional complex IQ')
    return x.astype(np.complex128)


def smooth(y, sigma):
    if not np.isfinite(sigma) or sigma <= 0:
        raise ValueError('sigma must be positive')
    return gaussian_filter1d(y.real, sigma, mode='reflect') + 1j*gaussian_filter1d(y.imag, sigma, mode='reflect')


class CausalWiener:
    """Calibrate on initial noise samples, then freeze weights. push() accepts one synchronized sample."""
    def __init__(self, calibration, taps=17, alpha=.3):
        if taps < 1 or calibration < taps + 3*taps or not np.isfinite(alpha) or alpha <= 0:
            raise ValueError('Need calibration >= 4*taps and positive alpha')
        self.calibration, self.taps, self.alpha = calibration, taps, alpha
        self.history = np.zeros((taps, 3), complex)
        self.rows, self.targets = [], []
        self.n, self.w = 0, None

    def push(self, y, refs):
        self.history[1:] = self.history[:-1].copy()
        self.history[0] = refs
        a = self.history.ravel().copy()
        if self.n < self.calibration:
            if self.n >= self.taps-1:
                self.rows.append(a)
                self.targets.append(y)
            if self.n == self.calibration-1:
                A, b = np.asarray(self.rows), np.asarray(self.targets)
                scale = np.sqrt(np.mean(abs(A)**2, axis=0))
                scale[scale == 0] = 1
                B = A/scale
                self.w = np.linalg.solve(B.conj().T@B + self.alpha*len(b)*np.eye(B.shape[1]), B.conj().T@b)/scale
                self.rows.clear(); self.targets.clear()
            out = y
        else:
            out = y - a@self.w
        self.n += 1
        return out


def wiener(y, refs, calibration, taps=17, alpha=.3):
    f = CausalWiener(calibration, taps, alpha)
    clean = np.array([f.push(v, r) for v,r in zip(y,refs)])
    return clean, f.w


def run(method):
    p = argparse.ArgumentParser(description=method)
    p.add_argument('nmr', help='B0 RX0 .npy')
    if method != 'gaussian':
        for name in ('z','xy1','xy2'): p.add_argument(name, help='EMI reference .npy')
    p.add_argument('--echo-start', type=int, help='first echo sample, inclusive; default round(0.342*N)')
    p.add_argument('--echo-end', type=int, help='first sample after echo; default round(0.713*N)')
    p.add_argument('--out', default=method+'_output')
    p.add_argument('--sample-rate', type=float, help='IQ samples/second, optional')
    if method in ('wiener','hybrid'):
        p.add_argument('--taps', type=int, default=1)
        p.add_argument('--alpha', type=float, default=3 if method == 'hybrid' else 1)
        p.add_argument('--calibration', type=int, help='initial noise samples; defaults to echo-start')
    if method in ('gaussian','hybrid'): p.add_argument('--sigma', type=float, default=.75)
    if method == 'direct': p.add_argument('--gains', type=complex, nargs=3, default=[1,1,1], help='fixed complex gains, no fitting')
    a = p.parse_args(); y = load(a.nmr); n = len(y)
    start = a.echo_start if a.echo_start is not None else (180 if n==512 else round(.342*n))
    end = a.echo_end if a.echo_end is not None else (350 if n==512 else round(.713*n))
    if not 0 < start < end < n: p.error('Require 0 < echo-start < echo-end < length')
    if a.sample_rate is not None and (not np.isfinite(a.sample_rate) or a.sample_rate <= 0): p.error('sample rate must be positive')
    if method != 'gaussian':
        refs = np.column_stack([load(a.z),load(a.xy1),load(a.xy2)])
        if len(refs)!=n: p.error('Receiver lengths must match')
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if method in ('wiener','hybrid'):
        cal = a.calibration if a.calibration is not None else start
        if not 0 < cal <= start: p.error('Calibration must end before echo')
        clean,w = wiener(y,refs,cal,a.taps,a.alpha)
        np.save(out/'weights.npy',w.reshape(a.taps,3))
        np.save(out/'estimated_emi.npy',y-clean)
        if method == 'hybrid':
            np.save(out/'wiener_only.npy',clean)
            clean = smooth(clean,a.sigma)
    elif method == 'gaussian': clean = smooth(y,a.sigma)
    else:
        clean = y-refs@np.asarray(a.gains)
        np.save(out/'estimated_emi.npy',y-clean)
    np.save(out/'denoised.npy',clean)
    np.save(out/'removed_component.npy',y-clean)
    # Identical post-echo evaluation region for all methods. Exclude a common edge guard.
    guard = max(48, int(np.ceil(4*getattr(a,'sigma',0))),getattr(a,'taps',1)-1)
    idx = np.arange(n); mask = (idx>=end+guard)&(idx<n-guard)
    if not mask.any(): p.error('No evaluation samples; adjust echo window or filter size')
    rms = lambda x: np.sqrt(np.mean(abs(x[mask])**2))
    r0,r1 = rms(y),rms(clean)
    p0,p1 = np.max(abs(y[start:end])),np.max(abs(clean[start:end]))
    with np.errstate(divide='ignore',invalid='ignore'):
        metrics = {'original_rms':r0,'denoised_rms':r1,'noise_suppression_db':20*np.log10(r0/r1),'echo_peak_retention_percent':100*p1/p0,'peak_snr_proxy_change_db':20*np.log10((p1/r1)/(p0/r0))}
    report = f'Method: {method}\nEcho: [{start}, {end})\nEvaluation: [{end+guard}, {n-guard})\n'+'\n'.join(f'{k}: {v:.8g}' for k,v in metrics.items())+'\nPeak SNR is a proxy, not ground-truth signal preservation.\n'
    print(report); (out/'metrics.txt').write_text(report)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    t = idx if a.sample_rate is None else idx/a.sample_rate*1000
    plt.figure(figsize=(11,4)); plt.plot(t,abs(y),label='Original',alpha=.7); plt.plot(t,abs(clean),label='Denoised',alpha=.8); plt.axvspan(t[start],t[end-1],alpha=.1,label='Echo'); plt.xlabel('Sample' if a.sample_rate is None else 'Time (ms)'); plt.ylabel('IQ magnitude'); plt.legend(); plt.tight_layout(); plt.savefig(out/'comparison.png',dpi=150); plt.close()
