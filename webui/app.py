"""Desktop entry point. Importing this module registers routes without starting workers."""
if __package__:
    from .jmweb import app, main
else:
    from jmweb import app, main


if __name__ == '__main__':
    main()
