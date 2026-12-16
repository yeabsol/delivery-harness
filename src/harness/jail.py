"""Run a command that can reach only what it is given. Linux Landlock, so it needs no extra user or privilege.

    python jail.py --read DIR ... --write DIR ... --bind PORT ... --connect PORT ... -- command

The builder and the generated apps run in here. Everything else on the disk is closed to them: the private checks,
the database, the tokens, and /proc, where another process's environment could be read. The limits also hold
for every child process and cannot be lifted again. If the kernel cannot do this, the command does not start.
"""

from __future__ import annotations

import ctypes
import os
import resource
import struct
import sys

CREATE, ADD_RULE, RESTRICT = 444, 445, 446  # system call numbers, the same on every 64-bit Linux
NEEDED_ABI = 4  # the first version that also limits TCP ports
FILE_READ = 1 << 0 | 1 << 2  # execute, read file
FILE_WRITE = FILE_READ | 1 << 1 | 1 << 14  # write, truncate
DIR_READ = FILE_READ | 1 << 3
ALL_FS = (1 << 15) - 1
BIND, CONNECT = 1, 2
SYSTEM = ("/usr", "/lib", "/lib64", "/bin", "/etc/ssl", "/etc/ld.so.cache", "/etc/localtime", "/dev/urandom")


def _call(number: int, *args) -> int:
    libc = ctypes.CDLL(None, use_errno=True)
    result = libc.syscall(ctypes.c_long(number), *args)
    if result < 0:
        raise OSError(ctypes.get_errno(), f"landlock call {number} failed")
    return result


def confine(read: list[str], write: list[str], bind: list[int], connect: list[int]) -> None:
    abi = _call(CREATE, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    if abi < NEEDED_ABI:
        raise OSError(f"landlock version {abi} is too old; {NEEDED_ABI} is needed")
    fields = [ALL_FS, BIND | CONNECT] + ([3] if abi >= 6 else [])  # 3: no signals or abstract sockets to others
    rules = struct.pack(f"={len(fields)}Q", *fields)
    ruleset = _call(CREATE, rules, ctypes.c_size_t(len(rules)), ctypes.c_uint32(0))
    for path, access in [*((p, DIR_READ) for p in read), *((p, ALL_FS) for p in write), ("/dev/null", FILE_WRITE)]:
        try:
            handle = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except FileNotFoundError:
            continue
        if not os.path.isdir(path):
            access &= FILE_WRITE
        _call(ADD_RULE, ruleset, 1, struct.pack("=Qi", access, handle), ctypes.c_uint32(0))
        os.close(handle)
    for ports, access in ((bind, BIND), (connect, CONNECT)):
        for port in ports:
            _call(ADD_RULE, ruleset, 2, struct.pack("=QQ", access, port), ctypes.c_uint32(0))
    ctypes.CDLL(None).prctl(38, 1, 0, 0, 0)  # no new privileges
    _call(RESTRICT, ruleset, ctypes.c_uint32(0))
    os.close(ruleset)


def main(arguments: list[str]) -> None:
    at = arguments.index("--")
    options, command = arguments[:at], arguments[at + 1:]
    given: dict[str, list[str]] = {"--read": list(SYSTEM), "--write": [], "--bind": [], "--connect": []}
    for name, value in zip(options[::2], options[1::2], strict=True):
        given[name].append(value)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (50_000_000, 50_000_000))
    confine(given["--read"], given["--write"], [int(p) for p in given["--bind"]], [int(p) for p in given["--connect"]])
    os.execvpe(command[0], command, os.environ)


def command(inner: list[str], *, read=(), write=(), bind=(), connect=()) -> list[str]:
    """The full command line for a confined process."""
    options = [str(part) for name, values in (("--read", read), ("--write", write), ("--bind", bind), ("--connect", connect))
               for value in values for part in (name, value)]
    return [sys.executable, "-I", os.path.abspath(__file__), *options, "--", *map(str, inner)]


if __name__ == "__main__":
    main(sys.argv[1:])
