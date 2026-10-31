"""Windows handle-relative file operations; no mutable parent-path relookup.

Uses the documented NtCreateFile RootDirectory and FILE_OPEN_REPARSE_POINT,
NtSetInformationFile for relative rename, and handle-based disposition.
https://learn.microsoft.com/windows/win32/api/winternl/nf-winternl-ntcreatefile
https://learn.microsoft.com/windows/win32/api/winbase/ns-winbase-file_rename_info
"""

import ctypes as c
from ctypes import wintypes as w
import msvcrt
import os
import stat
from types import SimpleNamespace


class UnicodeString(c.Structure):
    _fields_ = [('Length', w.USHORT), ('MaximumLength', w.USHORT), ('Buffer', w.LPWSTR)]


class ObjectAttributes(c.Structure):
    _fields_ = [('Length', w.ULONG), ('RootDirectory', w.HANDLE),
                ('ObjectName', c.POINTER(UnicodeString)), ('Attributes', w.ULONG),
                ('SecurityDescriptor', w.LPVOID), ('SecurityQualityOfService', w.LPVOID)]


class IOStatus(c.Structure):
    _fields_ = [('Status', c.c_void_p), ('Information', c.c_size_t)]


class Info(c.Structure):
    _fields_ = [('attrs', w.DWORD), ('created', w.FILETIME), ('accessed', w.FILETIME),
                ('written', w.FILETIME), ('volume', w.DWORD), ('size_high', w.DWORD),
                ('size_low', w.DWORD), ('links', w.DWORD),
                ('index_high', w.DWORD), ('index_low', w.DWORD)]


class WindowsDirectory:
    def __init__(self, path, stack, validate, *, deny_delete=False):
        self.validate = validate
        self.kernel = c.WinDLL('kernel32', use_last_error=True)
        self.nt = c.WinDLL('ntdll')
        self.create = self.nt.NtCreateFile
        self.create.argtypes = [c.POINTER(w.HANDLE), w.ULONG, c.POINTER(ObjectAttributes),
                               c.POINTER(IOStatus), w.LPVOID, w.ULONG, w.ULONG,
                               w.ULONG, w.ULONG, w.LPVOID, w.ULONG]
        self.create.restype = w.LONG
        self.error_code = self.nt.RtlNtStatusToDosError
        self.error_code.argtypes, self.error_code.restype = [w.LONG], w.ULONG
        self.rename = self.nt.NtSetInformationFile
        self.rename.argtypes = [w.HANDLE, c.POINTER(IOStatus), w.LPVOID, w.ULONG, w.ULONG]
        self.rename.restype = w.LONG
        self.close = self.kernel.CloseHandle
        self.close.argtypes, self.close.restype = [w.HANDLE], w.BOOL
        self.get = self.kernel.GetFileInformationByHandle
        self.get.argtypes, self.get.restype = [w.HANDLE, c.POINTER(Info)], w.BOOL
        self.set = self.kernel.SetFileInformationByHandle
        self.set.argtypes, self.set.restype = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD], w.BOOL
        drive, rest = os.path.splitdrive(path)
        if len(drive) != 2 or drive[1] != ':':
            raise OSError('Safe saving requires a local drive path (no UNC/device path).')
        share = 3 if deny_delete else 7
        handle = self.open(None, '\\??\\' + drive + '\\', 0x200A0, directory=True, share=share)
        stack.callback(self.close, handle)
        for part in (p for p in rest.split('\\') if p):
            validate(part)
            handle = self.open(handle, part, 0x200A0, directory=True, share=share)
            stack.callback(self.close, handle)
        self.handle = handle
        info = self.info(handle)
        self.identity = (info.volume, info.index_high, info.index_low)

    def open(self, parent, name, access, *, directory=False, create=False, share=7):
        buf = c.create_unicode_buffer(name)
        size = len(name.encode('utf-16-le'))
        if size > 65532:
            raise OSError('Path is too long.')
        string = UnicodeString(size, size + 2, c.cast(buf, w.LPWSTR))
        attrs = ObjectAttributes(c.sizeof(ObjectAttributes), parent, c.pointer(string), 0x40, None, None)
        result, status = w.HANDLE(), IOStatus()
        # SYNCHRONIZE; synchronous IO; OPEN_REPARSE_POINT (never follow the leaf).
        options = 0x20 | 0x00200000 | (1 if directory else 0)
        code = self.create(c.byref(result), access | 0x100000, c.byref(attrs),
                           c.byref(status), None, 0x80, share, 2 if create else 1,
                           options, None, 0)
        if code < 0:
            raise c.WinError(self.error_code(code))
        try:
            info = self.info(result.value)
            if info.attrs & 0x400:
                raise OSError('Paths through reparse points are refused.')
            if directory and not info.attrs & 0x10:
                raise OSError('Expected a directory.')
            return result.value
        except BaseException:
            self.close(result)
            raise

    def info(self, handle):
        info = Info()
        if not self.get(handle, c.byref(info)):
            raise c.WinError(c.get_last_error())
        return info

    def stat(self, leaf):
        self.validate(leaf)
        handle = self.open(self.handle, leaf, 0x80)
        try:
            return self._stat_handle(handle)
        finally:
            self.close(handle)

    def stat_handle(self, fd):
        return self._stat_handle(msvcrt.get_osfhandle(fd))

    def _stat_handle(self, handle):
        info = self.info(handle)
        return SimpleNamespace(st_mode=stat.S_IFDIR if info.attrs & 0x10 else stat.S_IFREG,
                                   st_file_attributes=info.attrs, st_dev=info.volume,
                                   st_ino=(info.index_high << 32) | info.index_low,
                                   st_size=(info.size_high << 32) | info.size_low,
                                   st_mtime_ns=((info.written.dwHighDateTime << 32) | info.written.dwLowDateTime) * 100)

    def open_new(self, leaf):
        self.validate(leaf)
        # Hold DELETE and deny sharing of write/delete until publication ends.
        handle = self.open(self.handle, leaf, 0x30082, create=True, share=1)
        try:
            self.require_private(handle)
            return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
        except BaseException:
            delete = w.BOOL(True)
            self.set(handle, 4, c.byref(delete), c.sizeof(delete))
            self.close(handle)
            raise

    def require_private(self, handle):
        """Only the current user, SYSTEM and administrators may mutate saves.

        Native rename cannot compare-and-swap a destination file ID. Refuse
        directories/files writable by other identities, instead of presenting
        pre-rename checks as protection in hostile shared folders. The current
        account and full-host administrators are trusted, not adversaries.
        """
        adv = c.WinDLL('advapi32', use_last_error=True)
        get = adv.GetSecurityInfo
        get.argtypes = [w.HANDLE, c.c_int, w.DWORD] + [w.LPVOID] * 5
        get.restype = w.DWORD
        sid_text = adv.ConvertSidToStringSidW
        sid_text.argtypes, sid_text.restype = [w.LPVOID, w.LPVOID], w.BOOL
        free = self.kernel.LocalFree
        free.argtypes, free.restype = [w.LPVOID], w.LPVOID
        def sid_string(sid):
            value = w.LPWSTR()
            if not sid_text(sid, c.byref(value)):
                raise c.WinError(c.get_last_error())
            try:
                return value.value
            finally:
                free(c.cast(value, w.LPVOID))
        token = w.HANDLE()
        open_token = adv.OpenProcessToken
        open_token.argtypes, open_token.restype = [w.HANDLE, w.DWORD, w.LPVOID], w.BOOL
        get_token = adv.GetTokenInformation
        get_token.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPVOID]
        get_token.restype = w.BOOL
        if not open_token(w.HANDLE(-1), 8, c.byref(token)):
            raise c.WinError(c.get_last_error())
        try:
            size = w.DWORD()
            get_token(token, 1, None, 0, c.byref(size))
            if not 0 < size.value <= 65536:
                raise OSError('Cannot establish report directory ownership.')
            buf = c.create_string_buffer(size.value)
            if not get_token(token, 1, buf, size, c.byref(size)):
                raise c.WinError(c.get_last_error())
            user = sid_string(c.c_void_p.from_buffer(buf).value)
        finally:
            self.close(token)
        trusted = {user, 'S-1-5-18', 'S-1-5-32-544'}
        owner, dacl, descriptor = w.LPVOID(), w.LPVOID(), w.LPVOID()
        code = get(handle, 1, 5, c.byref(owner), None, c.byref(dacl), None, c.byref(descriptor))
        if code:
            raise c.WinError(code)
        try:
            if not owner.value or sid_string(owner) not in trusted or not dacl.value:
                raise OSError('Choose a private report directory/file owned by your account.')
            valid = adv.IsValidAcl
            valid.argtypes, valid.restype = [w.LPVOID], w.BOOL
            if not valid(dacl):
                raise OSError('Cannot validate report permissions.')
            get_ace = adv.GetAce
            get_ace.argtypes, get_ace.restype = [w.LPVOID, w.DWORD, w.LPVOID], w.BOOL
            count = c.c_ushort.from_address(dacl.value + 4).value
            for index in range(count):
                ace = w.LPVOID()
                if not get_ace(dacl, index, c.byref(ace)):
                    raise c.WinError(c.get_last_error())
                kind = c.c_ubyte.from_address(ace.value).value
                flags = c.c_ubyte.from_address(ace.value + 1).value
                if flags & 8 or kind == 1:  # inherit-only or ordinary deny
                    continue
                if kind != 0:  # conditional/object/unknown ACEs fail closed
                    raise OSError('Complex report permissions are unsupported; choose a private folder.')
                mask = c.c_uint32.from_address(ace.value + 4).value
                if mask & 0x530D0156:
                    sid = sid_string(ace.value + 8)
                    if sid not in trusted | {'S-1-3-4'}:  # OWNER RIGHTS
                        raise OSError('Choose a private report directory/file without other writers.')
        finally:
            free(descriptor)

    def unlink(self, leaf):
        self.validate(leaf)
        handle = self.open(self.handle, leaf, 0x10080)
        try:
            delete = w.BOOL(True)
            if not self.set(handle, 4, c.byref(delete), c.sizeof(delete)):
                raise c.WinError(c.get_last_error())
        finally:
            self.close(handle)

    def discard(self, fd):
        delete = w.BOOL(True)
        if not self.set(msvcrt.get_osfhandle(fd), 4, c.byref(delete), c.sizeof(delete)):
            raise c.WinError(c.get_last_error())

    def replace(self, source, target, fd, existing):
        self.validate(source); self.validate(target)
        self.check_security(source, target)
        current = self.stat(target)
        if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != (
                existing.st_dev, existing.st_ino, existing.st_size, existing.st_mtime_ns):
            raise OSError('Report target changed before replacement.')
        # Rename the actual written object, never reopen the mutable source name.
        handle = msvcrt.get_osfhandle(fd)
        self._rename_handle(handle, target, replace=True)

    def publish_new(self, target, fd):
        self.validate(target)
        self._rename_handle(msvcrt.get_osfhandle(fd), target, replace=False)

    def _rename_handle(self, handle, target, *, replace):
        raw = target.encode('utf-16-le')
        class Rename(c.Structure):
            _fields_ = [('replace', w.DWORD), ('root', w.HANDLE), ('length', w.DWORD),
                        ('name', c.c_ubyte * (len(raw) + 2))]
        record = Rename(int(replace), self.handle, len(raw))
        c.memmove(c.addressof(record) + Rename.name.offset, raw, len(raw))
        status = IOStatus()
        code = self.rename(handle, c.byref(status), c.byref(record), c.sizeof(record), 10)
        if code < 0:
            raise c.WinError(self.error_code(code))

    def security(self, handle):
        """Owner, group, DACL and integrity label; no privilege changes."""
        adv = c.WinDLL('advapi32', use_last_error=True)
        get = adv.GetSecurityInfo
        get.argtypes = [w.HANDLE, c.c_int, w.DWORD] + [w.LPVOID] * 5
        get.restype = w.DWORD
        stringify = adv.ConvertSecurityDescriptorToStringSecurityDescriptorW
        stringify.argtypes = [w.LPVOID, w.DWORD, w.DWORD, w.LPVOID, w.LPVOID]
        stringify.restype = w.BOOL
        free = self.kernel.LocalFree
        free.argtypes, free.restype = [w.LPVOID], w.LPVOID
        descriptor, text = w.LPVOID(), w.LPWSTR()
        code = get(handle, 1, 0x17, None, None, None, None, c.byref(descriptor))
        if code:
            raise c.WinError(code)
        try:
            if not stringify(descriptor, 1, 0x17, c.byref(text), None):
                raise c.WinError(c.get_last_error())
            try:
                return text.value
            finally:
                free(c.cast(text, w.LPVOID))
        finally:
            free(descriptor)

    def check_security(self, source, target):
        """Fail before writing if a new object would lose existing protections."""
        first = self.open(self.handle, source, 0x20080)
        try:
            second = self.open(self.handle, target, 0x20080)
            try:
                self.require_private(second)
                if self.info(second).attrs & 0x4000:
                    raise OSError('Replacing an encrypted report is unsupported; choose a new name.')
                if self.security(first) != self.security(second):
                    raise OSError('Replacing this report would change its security permissions; choose a new name.')
            finally:
                self.close(second)
        finally:
            self.close(first)
