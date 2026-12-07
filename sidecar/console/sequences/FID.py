import os
from pathlib import Path
import datetime
import math
import numpy as np
from PyQt5 import uic

import matplotlib.pyplot as plt
import pickle

import pypulseq as pp  # type: ignore
import external.seq.adjustments_acq.config as cfg
from external.seq.adjustments_acq.scripts import run_pulseq
from sequences.common.get_trajectory import choose_pe_order
from sequences import PulseqSequence
from sequences.common import make_tse_3D
import common.logger as logger
from common.types import ResultItem
import common.helper as helper
log = logger.get_logger()
from common.ipc import Communicator

ipc_comm = Communicator(Communicator.ACQ)


class SequenceFID(PulseqSequence, registry_key=Path(__file__).stem):
    # Sequence parameters
    param_FA: int = 90
    param_ADC_samples: int = 4096
    param_ADC_duration: int = 6400
    param_NSA: int = 1

    @classmethod
    def get_readable_name(self) -> str:
        return "FID"

    @classmethod
    def get_description(self) -> str:
        return "Aquires the FID"

    def setup_ui(self, widget) -> bool:
        seq_path = os.path.dirname(os.path.abspath(__file__))
        uic.loadUi(f"{seq_path}/{self.get_name()}/interface.ui", widget)
        return True

    def get_parameters(self) -> dict:
        return {
            "FA": self.param_FA,
            "ADC_samples": self.param_ADC_samples,
            "ADC_duration": self.param_ADC_duration,
            "NSA": self.param_NSA
        }

    @classmethod
    def get_default_parameters(
        self,
    ) -> dict:
        return {
            "FA": 90,
            "ADC_samples": 4096,
            "ADC_duration": 6400,
            "NSA": self.param_NSA,
        }

    def set_parameters(self, parameters, scan_task) -> bool:
        self.problem_list = []
        try:
            self.param_FA = parameters["FA"]
            self.param_ADC_samples = parameters["ADC_samples"]
            self.param_ADC_duration = parameters["ADC_duration"]
            self.param_NSA = parameters.get("NSA", self.param_NSA) # This should result in the default value being used if NSA is not provided
        except Exception as exc:
            self.problem_list.append(f"FID parameter error: {exc!r} | got {parameters!r}") # Temp changes
            return False
        return self.validate_parameters(scan_task)

    def write_parameters_to_ui(self, widget) -> bool:
        widget.FA_SpinBox.setValue(self.param_FA)
        widget.ADC_samples_SpinBox.setValue(self.param_ADC_samples)
        widget.ADC_duration_SpinBox.setValue(self.param_ADC_duration)
        widget.NSA_SpinBox.setValue(self.param_NSA)
        return True

    def read_parameters_from_ui(self, widget, scan_task) -> bool:
        self.problem_list = []
        self.param_FA = widget.FA_SpinBox.value()
        self.param_ADC_samples = widget.ADC_samples_SpinBox.value()
        self.param_ADC_duration = widget.ADC_duration_SpinBox.value()
        self.param_NSA = widget.NSA_SpinBox.value()
        self.validate_parameters(scan_task)
        return self.is_valid()

    def validate_parameters(self, scan_task) -> bool:
        return self.is_valid()

    def calculate_sequence(self, scan_task) -> bool:
        log.info("Calculating sequence " + self.get_name())
        ipc_comm.send_status(f"Calculating sequence...")

        scan_task.processing.recon_mode = "bypass"
        self.seq_file_path = self.get_working_folder() + "/seq/acq0.seq"

        if not self.generate_pulseq():
            log.error("Unable to calculate sequence " + self.get_name())
            return False

        log.info("Done calculating sequence " + self.get_name())
        return True

    def run_sequence(self, scan_task) -> bool:
        log.info("Running sequence " + self.get_name())
        ipc_comm.send_status(f"Preparing scan...")

        # MARCOS_BOARDS, plus the receivers marked EMI when Settings > Record EMI during
        # scans is on; those record the same ADC windows as the MRI receivers.
        boards = cfg.MARCOS_SCAN_BOARDS
        rxd, rx_t = run_pulseq(
            seq_file=self.seq_file_path,
            rf_center=scan_task.adjustment.rf.larmor_frequency,
            tx_t=1,
            grad_t=10,
            tx_warmup=100,
            shim_x=0.0,
            shim_y=0.0,
            shim_z=0.0,
            grad_cal=False,
            save_np=True,
            save_mat=False,
            save_msgs=False,
            gui_test=False,
            case_path=self.get_working_folder(),
            raw_filename="raw",
            boards=boards,
        )

        # MultiExperiment returns {board_id: {"rx0": array, "rx1": array}}
        #Handle that result before the original single array code
        if isinstance(rxd, dict):
            if not any(np.asarray(data).size for channels in rxd.values()
                       for data in channels.values()):
                log.info("No raw data (hardware simulation or empty acquisition)")
                return True
            emi_receivers = {
                (board_id, f"rx{channel}")
                for board_id, settings in (boards or {}).items()
                for channel in settings.get("emi_channels", ())
            }
            first_channel = True
            for board_id, channels in rxd.items():
                for channel, data in channels.items():
                    if (board_id, channel) in emi_receivers:
                        continue  # plotted below, apart from the MRI signal
                    data = np.asarray(data)
                    if data.ndim != 1 or data.size == 0:
                        raise ValueError(f"Invalid or empty data for board {board_id}/{channel}")
                    # same averaging and transform as the original path
                    data_rs = np.reshape(
                        data, (int(data.shape[0] / self.param_NSA), self.param_NSA), order='F'
                    )
                    data_avg = np.average(data_rs, axis=1)
                    spectrum = np.fft.fftshift(np.fft.ifft(np.fft.fftshift(data_avg)))
                    label = f"Board {board_id} {channel.upper()}"
                    for kind, values, viewer in (
                            ("adc", np.abs(data_avg), 1),
                            ("fft", np.abs(spectrum), 2),
                    ):
                        plt.clf()
                        plt.title(f"{kind.upper()} - {label}")
                        plt.grid(True, color="#333")
                        plt.plot(values)
                        file_path = f"other/{kind}_board{board_id}_{channel}.plot"
                        with open(Path(self.get_working_folder()) / file_path, "wb") as file:
                            pickle.dump(plt.gcf(), file)
                        result = ResultItem()
                        result.name = f"{kind.upper()} {label}"
                        result.description = f"{kind.upper()} of acquired signal from {label}"
                        result.type = "plot"
                        result.autoload_viewer = viewer if first_channel else 0
                        result.primary = first_channel and kind == "fft"
                        result.file_path = file_path
                        scan_task.results.append(result)
                    first_channel = False
            for board_id, channel in sorted(emi_receivers):
                self._plot_emi_receiver(board_id, channel, rxd.get(board_id, {}).get(channel), scan_task)
            # run_pulseq(save_np=True) already saved each board/channel raw array, and
            # rawdata/raw_channels.json says which file is MRI or EMI and when the
            # samples were taken.
            log.info("Done running sequence " + self.get_name())
            return True

        if rxd is None or getattr(rxd, "size", 0) == 0:
            log.info("No raw data (hardware simulation or empty acquisition)")
            return True

        # Display the data

        # Compute the average
        rxd_rs = np.reshape(rxd, (int(rxd.shape[0]/self.param_NSA), self.param_NSA), order='F')
        log.info("New shape of rx data:", rxd_rs.shape)
        rxd_avg = (np.average(rxd_rs, axis=1))
        log.info("Done running sequence " + self.get_name())
        log.info("Plotting figures")
        
        plt.clf()
        plt.title(f"ADC Signal")
        plt.grid(True, color="#333")
        log.info("Plotting averaged raw signal")
        plt.plot(np.abs(rxd_avg))
        
        file = open(self.get_working_folder() + "/other/adc.plot", "wb")
        fig = plt.gcf()
        pickle.dump(fig, file)
        file.close()
        result = ResultItem()
        result.name = "ADC"
        result.description = "Acquired ADC signal"
        result.type = "plot"
        result.autoload_viewer = 1
        result.file_path = "other/adc.plot"
        scan_task.results.insert(0, result)

        plt.clf()
        plt.title(f"FFT of Signal")
        recon = np.fft.fftshift(np.fft.ifft(np.fft.fftshift(rxd_avg)))
        plt.grid(True, color="#333")
        plt.plot(np.abs(recon))
        file = open(self.get_working_folder() + "/other/fft.plot", "wb")
        fig = plt.gcf()
        pickle.dump(fig, file)
        file.close()
        result = ResultItem()
        result.name = "FFT"
        result.description = "FFT of ADC signal"
        result.type = "plot"
        result.autoload_viewer = 2
        result.primary = True
        result.file_path = "other/fft.plot"
        scan_task.results.insert(1, result)

        # Save the raw data file
        log.info("Saving rawdata, sequence " + self.get_name())
        self.raw_file_path = self.get_working_folder() + "/rawdata/raw.npy"
        np.save(self.raw_file_path, rxd)


        # file = open(self.get_working_folder() + "/other/fid.plot", "wb")
        # fig = plt.gcf()
        # pickle.dump(fig, file)
        # file.close()

        # result = ResultItem()
        # result.name = "ADC"
        # result.description = "Recorded ADC signal"
        # result.type = "plot"
        # result.primary = True
        # result.autoload_viewer = 1
        # result.file_path = "other/fid.plot"
        # scan_task.results.insert(result)

        # file = open(self.get_working_folder() + "/other/fid.plot", "wb")
        # fig = plt.gcf()
        # pickle.dump(fig, file)
        # file.close()

        # result = ResultItem()
        # result.name = "ADC"
        # result.description = "Recorded ADC signal"
        # result.type = "plot"
        # result.primary = True
        # result.autoload_viewer = 1
        # result.file_path = "other/fid.plot"
        # scan_task.results.append(result)


        log.info("Done running sequence " + self.get_name())
        return True

    def _plot_emi_receiver(self, board_id, channel, data, scan_task) -> None:
        """Plots of one EMI receiver recorded during the scan, kept apart from the MRI signal.

        Its samples come from the same ADC windows as the MRI signal; they are plotted as
        recorded, without NSA averaging.
        """
        label = f"Board {board_id} {channel.upper()}"
        data = np.asarray(data if data is not None else []).ravel()
        if data.size == 0:
            log.warning("EMI receiver %s returned no samples", label)
            return
        spectrum = np.fft.fftshift(np.fft.ifft(np.fft.fftshift(data)))
        for kind, values in (("adc", np.abs(data)), ("fft", np.abs(spectrum))):
            plt.clf()
            plt.title(f"EMI {kind.upper()} - {label}")
            plt.grid(True, color="#333")
            plt.plot(values)
            file_path = f"other/emi_{kind}_board{board_id}_{channel}.plot"
            with open(Path(self.get_working_folder()) / file_path, "wb") as file:
                pickle.dump(plt.gcf(), file)
            result = ResultItem()
            result.name = f"EMI {kind.upper()} {label}"
            result.description = f"{kind.upper()} of EMI receiver {label}, recorded during the ADC windows"
            result.type = "plot"
            result.autoload_viewer = 0
            result.primary = False
            result.file_path = file_path
            scan_task.results.append(result)

    def generate_pulseq(self) -> bool:
        output_file = self.seq_file_path

        alpha1 = self.param_FA
        alpha1_duration = 50e-6

        adc_num_samples = self.param_ADC_samples
        adc_duration = self.param_ADC_duration / 1e6  # us to s

        # ======
        # INITIATE SEQUENCE
        # ======

        seq = pp.Sequence()

        # ======
        # SET SYSTEM CONFIG TODO --> ?
        # ======
        system = pp.Opts(
            max_grad=100,
            grad_unit="mT/m",
            max_slew=4000,
            slew_unit="T/m/s",
            rf_ringdown_time=20e-6,
            rf_dead_time=100e-6,
            rf_raster_time=1e-6,
            adc_dead_time=20e-6,
        )

        # ======
        # CREATE EVENTS
        # ======

        rf1 = pp.make_block_pulse(
            flip_angle =  alpha1 * math.pi / 180, # change this back by removing the 2
            duration=alpha1_duration,
            delay=0e-6,
            system=system,
            use="excitation",
        )

        adc = pp.make_adc(
            num_samples=adc_num_samples, duration=adc_duration, delay=0, system=system
        )

        # ======
        # CONSTRUCT SEQUENCE
        # ======

        # Loop over phase encodes and define sequence blocks
        seq.add_block(rf1)
        seq.add_block(pp.make_delay(150e-6))
        seq.add_block(adc)

        # Check whether the timing of the sequence is correct
        ok, error_report = seq.check_timing()
        if ok:
            log.info("Timing check passed successfully")
        else:
            log.info("Timing check failed. Error listing follows:")
            [print(e) for e in error_report]

        try:
            seq.write(output_file)
            log.debug("Seq file stored")
        except:
            log.error("Could not write sequence file")
            return False

        return True
