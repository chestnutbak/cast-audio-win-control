import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import app


class VolumeTests(unittest.TestCase):
    def test_initial_unmuted_sync_sets_level_before_unmuting(self):
        cast = Mock()
        app.apply_volume(cast, None, (0.25, False, "Speakers"))
        self.assertEqual(cast.mock_calls, [
            call.set_volume(0.25, timeout=5),
            call.set_volume_muted(False, timeout=5),
        ])

    def test_initial_muted_sync_mutes_before_setting_level(self):
        cast = Mock()
        app.apply_volume(cast, None, (0.25, True, "Speakers"))
        self.assertEqual(cast.mock_calls, [
            call.set_volume_muted(True, timeout=5),
            call.set_volume(0.25, timeout=5),
        ])

    def test_unmute_sets_new_level_first(self):
        cast = Mock()
        app.apply_volume(cast, (0.2, True, "Speakers"), (0.7, False, "Speakers"))
        self.assertEqual(cast.mock_calls, [
            call.set_volume(0.7, timeout=5),
            call.set_volume_muted(False, timeout=5),
        ])

    def test_unchanged_volume_and_mute_do_not_send_commands(self):
        cast = Mock()
        app.apply_volume(cast, (0.2, False, "Old"), (0.2, False, "New"))
        cast.assert_not_called()
        self.assertEqual(cast.mock_calls, [])

    def test_failed_command_does_not_record_state(self):
        controller = app.Controller(queue.Queue())
        controller.cast = Mock()
        controller.cast.set_volume.side_effect = TimeoutError("not responding")
        with patch.object(app, "read_windows_volume", return_value=(0.5, False, "Speakers")):
            with self.assertRaises(TimeoutError):
                controller.sync()
        self.assertIsNone(controller.previous)

    def test_default_device_changes_are_synchronized(self):
        controller = app.Controller(queue.Queue())
        controller.cast = Mock()
        controller.previous = (0.2, False, "Old")
        with patch.object(app, "read_windows_volume", return_value=(0.8, True, "New")):
            controller.sync()
        self.assertEqual(controller.cast.mock_calls, [
            call.set_volume_muted(True, timeout=5),
            call.set_volume(0.8, timeout=5),
        ])
        self.assertEqual(controller.previous, (0.8, True, "New"))


class WorkerTests(unittest.TestCase):
    def test_connect_syncs_and_disconnects(self):
        events = queue.Queue()
        worker = app.Controller(events)
        worker.devices = [Mock(friendly_name="Test", uuid="device-1")]
        worker.browser = Mock()
        cast = Mock()
        cast.socket_client.is_alive.return_value = True
        with patch.object(app.comtypes, "CoInitialize"), \
             patch.object(app.comtypes, "CoUninitialize"), \
             patch.object(app.pychromecast, "get_chromecast_from_cast_info", return_value=cast), \
             patch.object(app, "read_windows_volume", return_value=(0.4, False, "Speakers")):
            worker.start()
            worker.actions.put(("connect", 0))
            self.assertEqual(events.get(timeout=2), ("status", "Connecting..."))
            self.assertEqual(events.get(timeout=2), ("volume", "Windows: Speakers - 40%"))
            self.assertEqual(events.get(timeout=2), ("connected", ("Test", "device-1")))
            self.assertEqual(worker.target, "device-1")
            cast.set_volume.assert_called_once_with(0.4, timeout=5)
            cast.set_volume_muted.assert_called_once_with(False, timeout=5)
            worker.actions.put(("disconnect", None))
            self.assertEqual(events.get(timeout=2), ("disconnected", "Disconnected."))
            self.assertIsNone(worker.target)
            cast.disconnect.assert_called_once_with(timeout=2)
            worker.actions.put(("quit", None))
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())

    def test_failed_rescan_discards_previous_devices(self):
        worker = app.Controller(queue.Queue())
        old_browser = Mock()
        worker.browser = old_browser
        worker.devices = [Mock()]
        with patch.object(app.pychromecast, "discover_chromecasts",
                          side_effect=OSError("discovery failed")):
            with self.assertRaises(OSError):
                worker.scan()
        old_browser.stop_discovery.assert_called_once()
        self.assertEqual(worker.devices, [])
        self.assertIsNone(worker.browser)

    def test_connection_error_is_reported_and_worker_remains_usable(self):
        events = queue.Queue()
        worker = app.Controller(events)
        worker.devices = [Mock(friendly_name="Test")]
        worker.browser = Mock()
        with patch.object(app.comtypes, "CoInitialize"), \
             patch.object(app.comtypes, "CoUninitialize"), \
             patch.object(app.pychromecast, "get_chromecast_from_cast_info",
                          side_effect=OSError("unreachable")):
            worker.start()
            worker.actions.put(("connect", 0))
            self.assertEqual(events.get(timeout=2), ("status", "Connecting..."))
            kind, message = events.get(timeout=2)
            self.assertEqual(kind, "error")
            self.assertIn("unreachable", message)
            worker.actions.put(("disconnect", None))
            self.assertEqual(events.get(timeout=2), ("disconnected", "Disconnected."))
            worker.actions.put(("quit", None))
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(events.get(timeout=2), ("stopped", None))


class ReconnectTests(unittest.TestCase):
    def test_retry_uses_uuid_not_name_or_list_position(self):
        worker = app.Controller(queue.Queue(), target="saved")
        worker.devices = [
            Mock(friendly_name="Same name", uuid="other"),
            Mock(friendly_name="Same name", uuid="saved"),
        ]
        with patch.object(worker, "scan"), patch.object(worker, "connect") as connect:
            worker.retry()
        connect.assert_called_once_with(1)

    def test_missing_device_is_retried_and_reported(self):
        events = queue.Queue()
        worker = app.Controller(events, target="saved")
        with patch.object(worker, "scan"), patch.object(app.time, "monotonic", return_value=100):
            worker.retry()
        self.assertEqual(worker.next_retry, 130)
        self.assertEqual(events.get_nowait()[0], "retrying")

    def test_connection_loss_is_queued_for_the_right_device(self):
        actions = queue.Queue()
        cast = Mock()
        listener = app.ConnectionListener(actions, cast)
        listener.new_connection_status(Mock(status=app.CONNECTION_STATUS_LOST))
        self.assertEqual(actions.get_nowait(), ("lost", cast))
        listener.new_connection_status(Mock(status="CONNECTED"))
        self.assertTrue(actions.empty())

    def test_remembered_device_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with patch.object(app, "SETTINGS_PATH", path):
                self.assertIsNone(app.load_target())
                app.save_target("device-1")
                self.assertEqual(app.load_target(), "device-1")

    def test_tray_states_have_distinct_colors_and_shapes(self):
        images = [app.tray_image(state).tobytes() for state in
                  ("connected", "working", "disconnected", "error")]
        self.assertEqual(len(set(images)), 4)


class InstallationTests(unittest.TestCase):
    def test_diagnostics_close_discovery_and_window(self):
        root = Mock()
        browser = Mock()
        with patch.object(app.tk, "Tk", return_value=root), \
             patch.object(app, "StartupManager") as startup_manager, \
             patch.object(app, "read_windows_volume"), \
             patch.object(app.pychromecast, "discover_chromecasts", return_value=([], browser)):
            app.check_installation()
        startup_manager.assert_called_once()
        browser.stop_discovery.assert_called_once()
        root.destroy.assert_called_once()

    def test_diagnostics_destroy_window_on_audio_failure(self):
        root = Mock()
        with patch.object(app.tk, "Tk", return_value=root), \
             patch.object(app, "StartupManager"), \
             patch.object(app, "read_windows_volume", side_effect=OSError("audio unavailable")):
            with self.assertRaises(OSError):
                app.check_installation()
        root.destroy.assert_called_once()


class StartupTests(unittest.TestCase):
    def test_gui_restores_previous_state_when_change_fails(self):
        window = app.App.__new__(app.App)
        window.root = Mock()
        window.startup = Mock()
        window.startup.get.return_value = False
        window.startup_enabled = True
        window.startup_manager = Mock()
        window.startup_manager.set_enabled.side_effect = PermissionError("denied")
        with patch.object(app.messagebox, "showerror") as showerror:
            window.change_startup()
        window.startup.set.assert_called_once_with(True)
        self.assertIn("denied", showerror.call_args.args[1])

    def test_source_shortcut_can_be_enabled_and_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = app.StartupManager(directory)
            with patch.object(manager, "approval", return_value=None):
                self.assertFalse(manager.is_enabled())
                manager.set_enabled(True)
                self.assertTrue(manager.is_enabled())
                shortcut = manager.shell.CreateShortcut(str(manager.path))
                self.assertEqual(shortcut.Arguments, manager.arguments)
                manager.set_enabled(False)
                self.assertFalse(manager.is_enabled())

    def test_installed_shortcut_does_not_overwrite_unrelated_link(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(app.sys, "frozen", True, create=True), \
             patch.object(app.sys, "executable", str(Path(directory) / "app.exe")):
            manager = app.StartupManager(directory)
            link = manager.shell.CreateShortcut(str(manager.path))
            link.TargetPath = str(Path(directory) / "other.exe")
            link.Save()
            with self.assertRaises(FileExistsError):
                manager.set_enabled(True)
            with self.assertRaises(FileExistsError):
                manager.set_enabled(False)
            self.assertTrue(manager.path.exists())

    def test_reenabling_windows_disabled_shortcut_updates_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = app.StartupManager(directory)
            disabled = bytes([3]) + bytes(11)
            with patch.object(manager, "approval", return_value=disabled), \
                 patch.object(app.winreg, "OpenKey") as open_key, \
                 patch.object(app.winreg, "SetValueEx") as set_value:
                manager.set_enabled(True)
                self.assertFalse(manager.is_enabled())
                set_value.assert_called_once_with(
                    open_key.return_value.__enter__.return_value,
                    manager.path.name, 0, app.winreg.REG_BINARY,
                    bytes([2]) + bytes(11),
                )

    def test_approval_failure_removes_new_shortcut(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = app.StartupManager(directory)
            with patch.object(manager, "approval", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    manager.set_enabled(True)
            self.assertFalse(manager.path.exists())


if __name__ == "__main__":
    unittest.main()
