"""Backward-compatible command for the packaged GrizzlyCloud route tool."""

from grizzlycloud.cloud_setup import create, main, render

__all__ = ["create", "main", "render"]

if __name__ == "__main__":
    raise SystemExit(main())
