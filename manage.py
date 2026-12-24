from storage import setup, staff
from pathlib import Path
import getpass
import sys
from jobs import backup
import os

os.umask(0o077)
if len(sys.argv) != 3 or sys.argv[1] not in ("admin", "backup"):
    sys.exit(
        "python manage.py admin email@example.org | python manage.py backup new-file.db"
    )
setup()
if sys.argv[1] == "admin":
    pw = getpass.getpass("Пароль сотрудника (от 12 символов) ")
    if pw != getpass.getpass("Повторите пароль "):
        sys.exit("Пароли не совпали")
    staff(sys.argv[2], pw)
    print("Доступ сотрудника настроен. Вход через /admin")
else:
    dest = Path(sys.argv[2])
    backup(dest)
    print("Копия проверена")
