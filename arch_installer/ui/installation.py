"""Installation worker and progress-screen behavior for the Urwid UI."""
from __future__ import annotations

import logging
import queue

import urwid

from ..storage import StorageTarget, preflight, partition_and_mount
from ..system import install_target, prepare_live_environment
from .theme import section


class InstallationMixin:
    def _install_screen(self):
        """Box-sized installation view; the log ListBox expands in the body."""
        self.progress_bar = urwid.ProgressBar("progress_empty", "progress", current=0, done=100)
        self.percent_text = urwid.Text("0%", align="center")
        self.progress_display = urwid.BoxAdapter(
            urwid.Overlay(
                urwid.Filler(self.percent_text, valign="middle"),
                urwid.Filler(self.progress_bar, valign="middle"),
                align="center", width=("relative", 100),
                valign="middle", height=1,
            ),
            height=1,
        )
        self.status = urwid.Text("Starting pre-installation checks…")
        self.log_walker = urwid.SimpleFocusListWalker([urwid.Text("Installation started.")])
        self.log_box = urwid.ListBox(self.log_walker)
        self.result = urwid.Text("")
        header = urwid.Pile([
            section("INSTALLATION IN PROGRESS"),
            self.status,
            self.progress_display,
            urwid.Divider(),
            section("INSTALLATION LOG"),
        ])
        return urwid.Frame(
            body=self.log_box,
            header=header,
            footer=self.result,
        )

    def _installation_worker(self, plan):
        class QueueHandler(logging.Handler):
            def emit(inner, record):
                self.messages.put(("log", inner.format(record)))
        handler = QueueHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        try:
            targets = [StorageTarget(d.device, d.stable_id, d.role, d.data_name) for d in plan.disks]
            minimum = (20 if plan.profile not in {"Minimal/CLI", "VM"} else 8) * 1024**3
            self.messages.put(("progress", (5, "Checking selected disks, active swap and mount status…")))
            blockers = preflight(targets, min_system_bytes=minimum)
            if blockers:
                raise RuntimeError("Storage checks failed: " + "; ".join(blockers))
            self.messages.put(("progress", (15, "Checking live environment and package repositories…")))
            warnings = prepare_live_environment(plan, self.hw)
            self.messages.put(("progress", (25, "Preparing selected disks…")))
            partition_and_mount(targets, filesystem=plan.filesystem, confirmed=True,
                                min_system_bytes=minimum, encryption_enabled=plan.encryption_enabled,
                                luks_passphrase=self.luks_passphrase or None)
            self.messages.put(("progress", (35, "Installing base system and selected packages…")))
            warnings += install_target(plan, self.hw, user_password=self.user_password,
                progress_callback=lambda percent, message: self.messages.put(("progress", (percent, message))))
            self.messages.put(("done", (True, list(dict.fromkeys(warnings)))))
        except Exception as exc:
            logging.exception("Installation failed")
            self.messages.put(("done", (False, str(exc))))
        finally:
            root_logger.removeHandler(handler)
            self.user_password = ""
            self.luks_passphrase = ""

    def _poll_messages(self, loop, user_data):
        while True:
            try:
                kind, payload = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                value, message = payload
                self.progress_bar.set_completion(max(0, min(100, int(value))))
                self.percent_text.set_text(f"{int(value):3d}%")
                self.status.set_text(str(message))
            elif kind == "log":
                self._append_log(str(payload))
            elif kind == "done":
                self.install_active = False
                self.install_done = True
                success, detail = payload
                if success:
                    self.progress_bar.set_completion(100)
                    self.percent_text.set_text("100%")
                    self.status.set_text("Installation completed successfully.")
                    message = "Remove the ISO and reboot."
                    if detail:
                        message += "\nWarnings: " + "; ".join(detail)
                else:
                    message = "INSTALLATION FAILED\n" + str(detail)
                    self.status.set_text("Installation failed.")
                self.result.set_text(message)
                self._append_log(message)
        if self.install_active:
            self.loop.set_alarm_in(0.2, self._poll_messages)

    def _append_log(self, line):
        self.log_walker.append(urwid.Text(line))
        if len(self.log_walker) > 500:
            del self.log_walker[0]
        self.log_box.set_focus(len(self.log_walker) - 1)
