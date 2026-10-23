"""Pin save-directory identity instead of re-resolving mutable parent paths."""

from contextlib import ExitStack
import os
import stat


class PinnedDirectory:
    """Windows and POSIX both use handle-relative operations and reject reparse/link components.

    Links/reparse components are unsupported. Failure to establish these
    protections fails the save, without falling back to path-only checks.
    """
    def __init__(self, path):
        if os.name == "nt":
            for part in os.path.splitdrive(path)[1].replace("/", "\\").split("\\"):
                if part and part not in (".", ".."):
                    validate_name(part)
        self.path = os.path.abspath(path)
        self.stack = ExitStack()
        self.fd = None

    def __enter__(self):
        try:
            if os.name == "nt":
                self._windows()
            elif os.name == "posix" and os.open in os.supports_dir_fd:
                self._posix()
            else:
                raise OSError("This platform does not support safe report saving.")
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *args):
        return self.stack.__exit__(*args)

    def _posix(self):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open("/", flags)
        self.stack.callback(os.close, fd)
        for part in self.path.split(os.sep):
            if part:
                fd = os.open(part, flags, dir_fd=fd)
                self.stack.callback(os.close, fd)
        self.fd = fd
        st = os.fstat(fd)
        self.identity = (st.st_dev, st.st_ino)

    def _windows(self):
        from .windows_directory import WindowsDirectory
        self.win = WindowsDirectory(self.path, self.stack, validate_name)
        self.identity = self.win.identity

    def name(self, leaf):
        validate_name(leaf)
        return os.path.join(self.path, leaf) if self.fd is None else leaf

    def stat(self, leaf):
        if os.name == "nt":
            return self.win.stat(leaf)
        return os.stat(self.name(leaf), dir_fd=self.fd, follow_symlinks=False)

    def open_new(self, leaf):
        if os.name == "nt":
            return self.win.open_new(leaf)
        return os.open(self.name(leaf), os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                       getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
                       0o600, dir_fd=self.fd)

    def unlink(self, leaf):
        if os.name == "nt":
            return self.win.unlink(leaf)
        os.unlink(self.name(leaf), dir_fd=self.fd)

    def require_private(self):
        """No portable atomic conditional replacement exists in hostile folders.

        Enforce a private destination, rather than claiming pathname checks
        alone protect against malicious directory writers.
        """
        if os.name == 'nt':
            return self.win.require_private(self.win.handle)
        current = os.fstat(self.fd)
        self._private_posix(current)
        if not hasattr(os, 'listxattr') or os.listxattr(self.fd):
            raise OSError('Report directories with extended permissions are unsupported.')

    @staticmethod
    def _private_posix(current):
        if current.st_uid != os.geteuid() or current.st_mode & 0o022:
            raise OSError('Choose a private report directory/file owned by your account, without other writers.')

    def verify_source(self, leaf, fd):
        current = self.win.stat_handle(fd) if os.name == 'nt' else os.fstat(fd)
        named = self.stat(leaf)
        if not stat.S_ISREG(named.st_mode) or not os.path.samestat(current, named):
            raise OSError('The newly written report name changed while saving.')

    def discard(self, leaf, fd):
        if os.name == 'nt':
            return self.win.discard(fd)
        self.verify_source(leaf, fd)
        self.unlink(leaf)

    def replace(self, source, target, fd, existing):
        self.require_private()
        self.verify_source(source, fd)
        if os.name == "nt":
            return self.win.replace(source, target, fd, existing)
        current = self._posix_metadata(target)
        prepared = os.fstat(fd)
        if (not os.path.samestat(current, existing)
                or (current.st_size, current.st_mtime_ns) != (existing.st_size, existing.st_mtime_ns)
                or (current.st_uid, current.st_gid, current.st_mode & 0o777)
                != (prepared.st_uid, prepared.st_gid, prepared.st_mode & 0o777)):
            raise OSError('Report target changed before replacement.')
        os.replace(self.name(source), self.name(target), src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def _posix_metadata(self, leaf):
        fd = os.open(self.name(leaf), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            current = os.fstat(fd)
            if not stat.S_ISREG(current.st_mode):
                raise OSError('Report target is not a regular file.')
            self._private_posix(current)
            if not hasattr(os, 'listxattr') or os.listxattr(fd):
                raise OSError('Replacing a report with extended security metadata is unsupported.')
            return current
        finally:
            os.close(fd)

    def prepare_replace(self, source, target, fd, existing):
        if os.name == 'nt':
            return self.win.check_security(source, target)
        current = self._posix_metadata(target)
        if not os.path.samestat(current, existing):
            raise OSError('Report target changed before replacement.')
        os.fchown(fd, current.st_uid, current.st_gid)
        os.fchmod(fd, current.st_mode & 0o777)


def validate_name(name):
    if not name or name in (".", "..") or os.sep in name or (os.altsep and os.altsep in name):
        raise OSError("Invalid report path component.")
    if os.name == "nt":
        stem = name.split(".", 1)[0].upper()
        if (name.endswith((".", " ")) or any(c in '<>:"|?*' or ord(c) < 32 for c in name)
                or stem in {"CON", "PRN", "AUX", "NUL"}
                or stem in {f"{p}{n}" for p in ("COM", "LPT") for n in "123456789¹²³"}):
            raise OSError("Windows device, stream or ambiguous path names are refused.")
