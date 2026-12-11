"""Demo durumunu sıfırlar: onaylanan aksiyonların etkileri, aksiyon kayıtları ve konuşma hafızası.

Kullanım:  python -m scripts.reset_demo

Not: Hafıza veritabanı dosyası silinmez, içi boşaltılır. Uygulama açıkken dosyayı silmek
açık SQLite bağlantısını bozar ("disk I/O error").
"""

import sqlite3

from incident_assistant.approval import get_action_store
from incident_assistant.config import get_settings
from incident_assistant.repository import get_repository


def clear_memory() -> None:
    path = get_settings().memory_db_path
    if not path.exists():
        return
    with sqlite3.connect(path) as conn:
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for table in tables:
            conn.execute(f'DELETE FROM "{table}"')


def main() -> None:
    get_repository().reset_state()
    get_action_store().reset()
    clear_memory()
    print("Demo durumu sıfırlandı.")


if __name__ == "__main__":
    main()
