"""Stable imports for Windows boot tasks, external proxy adapters and health checks."""

from deploy.production import cli, configure, main, validate_mail

__all__ = ['cli', 'configure', 'main', 'validate_mail']


if __name__ == '__main__':
    cli()
