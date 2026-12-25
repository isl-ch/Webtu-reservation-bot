# Boot service installation

Run `bash setup.sh` from the project directory as your normal user and accept the boot-service installation prompt. Setup requests sudo only for installing the systemd service.

The installer generates the service using the current project location, project owner, selected runtime and timezone. It validates the unit before installing it. A generated service is specific to one PC and is not included in the published source.

To preview the service without installing:

```bash
python3 tools/install_startup.py
```

To install directly after preparing the environment:

```bash
sudo python3 tools/install_startup.py --install --minutes 20 --timezone Africa/Algiers
```

Use `--minutes 0` for continuous operation. Use the interactive setup to change settings without editing the unit by hand. Never put account credentials or a signing key inside a service file.
