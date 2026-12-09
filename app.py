import ctypes
import json
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import winreg
from pathlib import Path
from tkinter import messagebox, ttk

import comtypes
import comtypes.client
import pychromecast
import pystray
from PIL import Image, ImageDraw
from pycaw.pycaw import AudioUtilities
from pychromecast.socket_client import CONNECTION_STATUS_LOST


POLL_SECONDS = 0.25
SCAN_SECONDS = 5
RETRY_SECONDS = 30
SETTINGS_PATH = Path(os.environ["APPDATA"]) / "ChromecastVolume" / "settings.json"
STARTUP_APPROVAL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"


class StartupManager:
    def __init__(self, directory=None):
        self.shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
        if getattr(sys, "frozen", False):
            self.executable = Path(sys.executable)
            self.arguments = "--minimized"
            name = "Cast Audio Win Control.lnk"
            self.working_directory = self.executable.parent
        else:
            self.executable = Path(sys.executable).with_name("pythonw.exe")
            script = Path(__file__).resolve()
            self.arguments = f'"{script}" --minimized'
            name = "Chromecast Volume.lnk"
            self.working_directory = script.parent
        folder = Path(directory) if directory is not None else Path(self.shell.SpecialFolders("Startup"))
        self.path = folder / name

    def approval(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVAL_KEY) as key:
                data, kind = winreg.QueryValueEx(key, self.path.name)
        except FileNotFoundError:
            return None
        if kind != winreg.REG_BINARY or not data or data[0] not in (2, 3):
            raise ValueError("Windows returned an unrecognized startup approval state.")
        return data

    def is_enabled(self):
        if not self.path.exists():
            return False
        shortcut = self.shell.CreateShortcut(str(self.path))
        target = os.path.normcase(os.path.abspath(shortcut.TargetPath))
        expected = os.path.normcase(os.path.abspath(self.executable))
        if target != expected or shortcut.Arguments.casefold() != self.arguments.casefold():
            raise FileExistsError(f"A different shortcut already exists at {self.path}.")
        approval = self.approval()
        return approval is None or approval[0] == 2

    def set_enabled(self, enabled):
        exists = self.path.exists()
        if exists:
            self.is_enabled()
        if not enabled:
            if exists:
                self.path.unlink()
            return
        if not exists:
            shortcut = self.shell.CreateShortcut(str(self.path))
            shortcut.TargetPath = str(self.executable)
            shortcut.Arguments = self.arguments
            shortcut.WorkingDirectory = str(self.working_directory)
            shortcut.Description = "Sync Windows volume to Chromecast"
            shortcut.Save()
        try:
            approval = self.approval()
            if approval is not None and approval[0] == 3:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVAL_KEY, 0,
                                    winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, self.path.name, 0, winreg.REG_BINARY,
                                      bytes([2]) + approval[1:])
        except (OSError, ValueError):
            if not exists:
                self.path.unlink()
            raise


def load_target():
    if not SETTINGS_PATH.exists():
        return None
    data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    target = data.get("device_uuid")
    if not isinstance(target, str) or not target:
        raise ValueError("The saved Chromecast identifier is invalid.")
    return target


def save_target(target):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps({"device_uuid": target}), encoding="utf-8")


def tray_image(state):
    color = {
        "connected": "#1b9e4b",
        "working": "#e6a700",
        "disconnected": "#777777",
        "error": "#c52b2b",
    }[state]
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, 61, 61), fill=color, outline="white", width=3)
    if state == "connected":
        draw.line((16, 33, 27, 44, 49, 21), fill="white", width=6)
    elif state == "working":
        draw.ellipse((28, 16, 36, 24), fill="white")
        draw.ellipse((28, 29, 36, 37), fill="white")
        draw.ellipse((28, 42, 36, 50), fill="white")
    elif state == "error":
        draw.line((32, 16, 32, 37), fill="white", width=6)
        draw.ellipse((29, 44, 35, 50), fill="white")
    else:
        draw.line((18, 32, 46, 32), fill="white", width=6)
    return image


class ConnectionListener:
    def __init__(self, actions, cast):
        self.actions = actions
        self.cast = cast

    def new_connection_status(self, status):
        if status.status == CONNECTION_STATUS_LOST:
            self.actions.put(("lost", self.cast))


def read_windows_volume():
    device = AudioUtilities.GetSpeakers()
    endpoint = device.EndpointVolume
    return (
        round(endpoint.GetMasterVolumeLevelScalar(), 3),
        bool(endpoint.GetMute()),
        device.FriendlyName,
    )


def apply_volume(cast, previous, current):
    level, muted, _ = current
    old_level, old_muted = previous[:2] if previous is not None else (None, None)

    # Mute first to avoid briefly playing at an old or unexpectedly loud level.
    if muted and old_muted is not True:
        cast.set_volume_muted(True, timeout=5)
    if level != old_level:
        cast.set_volume(level, timeout=5)
    if not muted and old_muted is not False:
        cast.set_volume_muted(False, timeout=5)


class Controller(threading.Thread):
    def __init__(self, events, target=None):
        super().__init__(daemon=True)
        self.events = events
        self.actions = queue.Queue()
        self.browser = None
        self.devices = []
        self.cast = None
        self.previous = None
        self.target = target
        self.next_retry = 0

    def emit(self, kind, value=None):
        self.events.put((kind, value))

    def disconnect(self):
        cast, self.cast = self.cast, None
        self.previous = None
        if cast is not None and cast.socket_client.is_alive():
            cast.disconnect(timeout=2)

    def scan(self):
        self.disconnect()
        self.devices = []
        if self.browser is not None:
            self.browser.stop_discovery()
            self.browser = None
        self.emit("status", "Searching the local network...")
        self.devices, self.browser = pychromecast.discover_chromecasts(
            timeout=SCAN_SECONDS
        )
        self.devices.sort(key=lambda device: (device.friendly_name or "").casefold())
        self.emit("devices", [device.friendly_name or str(device.uuid) for device in self.devices])
        self.emit(
            "status",
            "Select a device and connect." if self.devices else
            "No Chromecast found. Check your network and try Scan again.",
        )

    def connect(self, index):
        self.disconnect()
        self.emit("status", "Connecting...")
        self.cast = pychromecast.get_chromecast_from_cast_info(
            self.devices[index], self.browser.zc, timeout=5, retry_wait=2
        )
        self.cast.register_connection_listener(ConnectionListener(self.actions, self.cast))
        self.cast.wait(timeout=10)
        self.sync()
        self.target = str(self.devices[index].uuid)
        self.emit("connected", (self.devices[index].friendly_name, self.target))

    def retry(self):
        self.next_retry = time.monotonic() + RETRY_SECONDS
        self.scan()
        for index, device in enumerate(self.devices):
            if str(device.uuid) == self.target:
                self.connect(index)
                return
        self.next_retry = time.monotonic() + RETRY_SECONDS
        self.emit("retrying", "Saved Chromecast not found; retrying in 30 seconds.")

    def sync(self):
        current = read_windows_volume()
        if current != self.previous:
            apply_volume(self.cast, self.previous, current)
            self.previous = current
            level, muted, name = current
            suffix = " (muted)" if muted else ""
            self.emit("volume", f"Windows: {name} - {level:.0%}{suffix}")

    def run(self):
        comtypes.CoInitialize()
        try:
            while True:
                try:
                    action, value = self.actions.get(timeout=POLL_SECONDS)
                except queue.Empty:
                    action, value = "poll", None
                try:
                    if action == "quit":
                        break
                    if action == "scan":
                        self.target = None
                        self.scan()
                    elif action == "connect":
                        self.target = None
                        self.connect(value)
                    elif action == "disconnect":
                        self.target = None
                        self.disconnect()
                        self.emit("disconnected", "Disconnected.")
                    elif action == "lost" and value is self.cast:
                        self.disconnect()
                        self.next_retry = time.monotonic() + RETRY_SECONDS
                        self.emit("retrying", "Connection lost; retrying in 30 seconds.")
                    elif action == "poll" and self.cast is not None:
                        self.sync()
                    elif action == "poll" and self.target and time.monotonic() >= self.next_retry:
                        self.retry()
                except Exception as exc:
                    logging.exception("Chromecast volume control failed")
                    try:
                        self.disconnect()
                    except Exception:
                        logging.exception("Failed to disconnect Chromecast")
                    if self.target:
                        self.next_retry = time.monotonic() + RETRY_SECONDS
                    suffix = " Retrying in 30 seconds." if self.target else ""
                    self.emit("error", f"{type(exc).__name__}: {exc}.{suffix}")
        finally:
            try:
                self.disconnect()
                if self.browser is not None:
                    self.browser.stop_discovery()
            except Exception:
                logging.exception("Failed to clean up Chromecast connection")
            finally:
                comtypes.CoUninitialize()
                self.emit("stopped")


class App:
    def __init__(self, root, target=None, minimized=False):
        self.root = root
        root.title("Chromecast volume")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Unmap>", self.on_minimize)
        self.events = queue.Queue()
        self.worker = Controller(self.events, target)
        self.saved_target = target
        self.closing = False
        self.tray = pystray.Icon(
            "chromecast-volume",
            tray_image("working"),
            "Chromecast volume: starting",
            menu=pystray.Menu(
                pystray.MenuItem("Show", self.tray_show, default=True),
                pystray.MenuItem("Exit", self.tray_exit),
            ),
        )

        frame = ttk.Frame(root, padding=16)
        frame.grid(sticky="nsew")
        ttk.Label(frame, text="Chromecast volume", font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Windows volume and mute will also control the selected Chromecast.",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 12))

        self.devices = ttk.Combobox(frame, state="disabled", width=42)
        self.devices.grid(row=2, column=0, sticky="ew", padx=(0, 8))
        self.scan_button = ttk.Button(frame, text="Scan", command=self.scan)
        self.scan_button.grid(row=2, column=1, padx=(0, 8))
        self.connect_button = ttk.Button(frame, text="Connect", command=self.connect)
        self.connect_button.grid(row=2, column=2)
        self.status = tk.StringVar(value="Starting...")
        self.volume = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.status, wraplength=500).grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(12, 0)
        )
        ttk.Label(frame, textvariable=self.volume, wraplength=500).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(5, 0)
        )
        self.startup = tk.BooleanVar(value=False)
        self.startup_checkbox = ttk.Checkbutton(
            frame, text="Start when I sign in to Windows",
            variable=self.startup, command=self.change_startup,
        )
        self.startup_checkbox.grid(row=5, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.startup_manager = None
        self.startup_enabled = False
        self.connected = False
        self.busy = True
        self.set_controls()
        if minimized:
            root.withdraw()
        self.tray.run_detached()
        self.worker.start()
        self.refresh_startup()
        if not target:
            self.scan()
        self.root.after(100, self.process_events)

    def tray_show(self, icon, item):
        self.events.put(("show", None))

    def tray_exit(self, icon, item):
        self.events.put(("exit", None))

    def set_tray(self, state, description):
        self.tray.icon = tray_image(state)
        self.tray.title = f"Chromecast volume: {description}"[:127]

    def hide(self):
        self.root.withdraw()

    def on_minimize(self, event):
        if event.widget is self.root and self.root.state() == "iconic":
            self.root.after_idle(self.hide)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.refresh_startup()

    def refresh_startup(self):
        try:
            if self.startup_manager is None:
                self.startup_manager = StartupManager()
            self.startup_enabled = self.startup_manager.is_enabled()
            self.startup.set(self.startup_enabled)
            self.startup_checkbox.configure(state="normal")
        except (OSError, ValueError, comtypes.COMError) as exc:
            self.startup_checkbox.configure(state="disabled")
            self.root.deiconify()
            messagebox.showerror("Startup settings", f"Could not read startup settings: {exc}", parent=self.root)

    def change_startup(self):
        try:
            self.startup_manager.set_enabled(self.startup.get())
            self.startup_enabled = self.startup_manager.is_enabled()
            self.startup.set(self.startup_enabled)
        except (OSError, ValueError, comtypes.COMError) as exc:
            self.startup.set(self.startup_enabled)
            messagebox.showerror("Startup settings", f"Could not change startup settings: {exc}", parent=self.root)

    def set_controls(self):
        available = bool(self.devices["values"])
        self.devices.configure(state="readonly" if available and not self.busy and not self.connected else "disabled")
        self.scan_button.configure(state="disabled" if self.busy or self.connected else "normal")
        self.connect_button.configure(
            text="Disconnect" if self.connected else "Connect",
            state="normal" if not self.busy and (self.connected or available) else "disabled",
        )

    def scan(self):
        self.busy = True
        self.volume.set("")
        self.devices["values"] = ()
        self.devices.set("")
        self.set_tray("working", "searching")
        self.set_controls()
        self.worker.actions.put(("scan", None))

    def connect(self):
        self.busy = True
        self.set_tray("working", "disconnecting" if self.connected else "connecting")
        self.set_controls()
        if self.connected:
            self.worker.actions.put(("disconnect", None))
        else:
            self.worker.actions.put(("connect", self.devices.current()))

    def exit(self):
        if not self.closing:
            self.closing = True
            self.busy = True
            self.set_controls()
            self.status.set("Closing...")
            self.worker.actions.put(("quit", None))

    def process_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "stopped":
                    self.tray.stop()
                    self.root.destroy()
                    return
                if self.closing:
                    continue
                if kind == "show":
                    self.show()
                elif kind == "exit":
                    self.exit()
                elif kind == "devices":
                    self.devices["values"] = value
                    if value:
                        self.devices.current(0)
                elif kind == "status":
                    self.status.set(value)
                    if value == "Searching the local network..." or value == "Connecting...":
                        self.busy = True
                        self.set_tray("working", value)
                    else:
                        self.busy = False
                        self.set_tray("disconnected", value)
                elif kind == "volume":
                    self.volume.set(value)
                elif kind == "connected":
                    self.connected = True
                    self.busy = False
                    name, target = value
                    self.status.set(f"Connected to {name}. Use the Windows volume controls.")
                    self.set_tray("connected", f"connected to {name}")
                    if target != self.saved_target:
                        try:
                            save_target(target)
                            self.saved_target = target
                        except (OSError, ValueError) as exc:
                            self.status.set(f"Connected, but could not save device for startup: {exc}")
                            self.show()
                            messagebox.showerror("Chromecast volume", self.status.get(), parent=self.root)
                elif kind == "disconnected":
                    self.connected = False
                    self.busy = False
                    self.volume.set("")
                    self.status.set(value)
                    self.set_tray("disconnected", value)
                elif kind == "retrying":
                    self.connected = False
                    self.busy = False
                    self.volume.set("")
                    self.status.set(value)
                    self.set_tray("working", value)
                elif kind == "error":
                    self.connected = False
                    self.busy = False
                    self.volume.set("")
                    self.status.set(f"Disconnected: {value}")
                    self.set_tray("error", value)
                self.set_controls()
        except queue.Empty:
            pass
        self.root.after(100, self.process_events)


def check_installation():
    root = tk.Tk()
    root.withdraw()
    try:
        root.update()
        tray_image("connected")
        StartupManager()
        read_windows_volume()
        _, browser = pychromecast.discover_chromecasts(timeout=SCAN_SECONDS)
        browser.stop_discovery()
    finally:
        root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-installation"]:
        check_installation()
        sys.exit(0)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    mutex = kernel32.CreateMutexW(None, False, "Local\\ChromecastVolumeApp")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        kernel32.CloseHandle(mutex)
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("Chromecast volume", "The app is already running in the notification area.")
        root.destroy()
        sys.exit(0)
    root = tk.Tk()
    try:
        try:
            target = load_target()
        except (OSError, ValueError, TypeError) as exc:
            target = None
            messagebox.showerror("Chromecast volume", f"Could not load the saved device: {exc}", parent=root)
        App(root, target=target, minimized="--minimized" in sys.argv)
        root.mainloop()
    finally:
        kernel32.CloseHandle(mutex)
