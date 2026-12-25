"""Collect the Tcl/Tk pair actually loaded by the build interpreter, not PATH."""
from PyInstaller import isolated


@isolated.decorate
def loaded_tk_runtime():
    import ctypes
    import _tkinter
    import pefile
    from pathlib import Path
    import tkinter
    from tkinter import ttk

    window = tkinter.Tk()
    window.withdraw()
    try:
        ttk.Progressbar(window).pack()
        window.update_idletasks()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        kernel.GetModuleHandleW.restype = ctypes.c_void_p
        kernel.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
        kernel.GetModuleFileNameW.restype = ctypes.c_uint
        kernel.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        kernel.GetProcAddress.restype = ctypes.c_void_p
        # Inspect the interpreter extension's actual imports rather than assuming
        # that Tcl/Tk 8 and 9 use the same DLL naming convention.
        with pefile.PE(_tkinter.__file__) as binary:
            imports = {entry.dll.decode("ascii") for section in
                       ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
                       for entry in getattr(binary, section, [])}
        libraries = {}
        for package, symbol in (("Tcl", b"Tcl_GetVersion"), ("Tk", b"Tk_Init")):
            matches = []
            for name in sorted(imports):
                handle = kernel.GetModuleHandleW(name)
                if handle and kernel.GetProcAddress(handle, symbol):
                    buffer = ctypes.create_unicode_buffer(32768)
                    if not kernel.GetModuleFileNameW(handle, buffer, len(buffer)):
                        raise ctypes.WinError(ctypes.get_last_error())
                    path = Path(buffer.value)
                    if path.is_file():
                        matches.append(path)
            if len(matches) != 1:
                version = window.tk.call("package", "present", package)
                raise RuntimeError(f"Expected one loaded {package} {version} DLL, found {len(matches)}")
            libraries[matches[0].name] = str(matches[0])
        return {
            "libraries": libraries,
            "tcl_data": window.tk.eval("info library"),
            "tk_data": window.tk.eval("set tk_library"),
            "tcl_version": window.tk.call("package", "present", "Tcl"),
            "tk_version": window.tk.call("package", "present", "Tk"),
        }
    finally:
        window.destroy()
