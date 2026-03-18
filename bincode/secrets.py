from __future__ import annotations

import json
import warnings
from pathlib import Path

from bincode.config import config_dir


class SecretStore:
    """Persistent secret storage using the OS keyring with a JSON file fallback.

    When the system keyring (via the ``keyring`` library) is not available
    or raises an error, secrets are stored in a plain-text
    ``~/.bincode/secrets.json`` file.  A warning is emitted the first time
    the fallback is used so that users are aware of the reduced security.
    """

    _fallback_warned = False

    def __init__(self, service_name: str = "bincode") -> None:
        self.service_name = service_name
        self._fallback_path = config_dir() / "secrets.json"
        self._keyring = self._load_keyring()
        if self._keyring is None and not SecretStore._fallback_warned:
            SecretStore._fallback_warned = True
            warnings.warn(
                "System keyring is not available. "
                f"Secrets will be stored in plain text at {self._fallback_path}. "
                "Install the 'keyring' package for secure storage.",
                UserWarning,
                stacklevel=2,
            )

    @staticmethod
    def _load_keyring():
        try:
            import keyring

            return keyring
        except Exception:
            return None

    def get_secret(self, name: str) -> str | None:
        """Retrieve a single secret by *name*, returning ``None`` if absent."""
        if self._keyring is not None:
            try:
                value = self._keyring.get_password(self.service_name, name)
                if value:
                    return value
            except Exception:
                pass
        return self._get_fallback_secret(name)

    def get_secret_list(self, name: str) -> list[str]:
        """Retrieve a list of secrets stored under *name*.

        The raw value is first tried as JSON; if that fails it is split
        on commas, semicolons, and newlines.
        """
        raw = self.get_secret(name)
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return self._normalize_values([str(v) for v in parsed])
        except Exception:
            pass
        return self._normalize_values(raw.replace(";", "\n").replace(",", "\n").splitlines())

    def set_secret(self, name: str, value: str) -> None:
        """Store a single secret under *name*."""
        if self._keyring is not None:
            try:
                self._keyring.set_password(self.service_name, name, value)
                return
            except Exception:
                pass
        self._set_fallback_secret(name, value)

    def set_secret_list(self, name: str, values: list[str]) -> None:
        """Store a list of secrets as a JSON array under *name*."""
        normalized = self._normalize_values(values)
        payload = json.dumps(normalized, ensure_ascii=False)
        self.set_secret(name, payload)

    def delete_secret(self, name: str) -> None:
        """Remove the secret identified by *name* from all backends."""
        if self._keyring is not None:
            try:
                self._keyring.delete_password(self.service_name, name)
            except Exception:
                pass
        self._delete_fallback_secret(name)

    @staticmethod
    def _normalize_values(values: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for value in values:
            text = (value or "").strip()
            if not text or text in seen:
                continue
            out.append(text)
            seen.add(text)
        return out

    def _read_fallback(self) -> dict[str, str]:
        if not self._fallback_path.exists():
            return {}
        with self._fallback_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
        return {}

    def _write_fallback(self, data: dict[str, str]) -> None:
        self._fallback_path.parent.mkdir(parents=True, exist_ok=True)
        with self._fallback_path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)

    def _get_fallback_secret(self, name: str) -> str | None:
        data = self._read_fallback()
        return data.get(name)

    def _set_fallback_secret(self, name: str, value: str) -> None:
        data = self._read_fallback()
        data[name] = value
        self._write_fallback(data)

    def _delete_fallback_secret(self, name: str) -> None:
        data = self._read_fallback()
        if name in data:
            del data[name]
            self._write_fallback(data)
