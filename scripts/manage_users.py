"""Управление веб-администраторами: создание, список, удаление, смена пароля."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.models.user import (
    create_user,
    delete_user,
    list_users,
    set_password,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Управление администраторами")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="Создать администратора")
    create.add_argument("username")
    create.add_argument("password")
    create.add_argument("--role", default="user", choices=("user", "main_admin"))

    sub.add_parser("list", help="Список администраторов")

    delete = sub.add_parser("delete", help="Удалить администратора")
    delete.add_argument("username")

    password = sub.add_parser("password", help="Сменить пароль")
    password.add_argument("username")
    password.add_argument("password")

    args = parser.parse_args()

    if args.command == "create":
        create_user(args.username, args.password, args.role)
        print(f"Создан администратор: {args.username}")
    elif args.command == "list":
        users = list_users()
        if not users:
            print("Администраторов нет")
        for user in users:
            print(f"{user['id']}\t{user['username']}\t{user['role']}\t{user['created_at']}")
    elif args.command == "delete":
        target = next((u for u in list_users() if u["username"] == args.username), None)
        if not target:
            print("Пользователь не найден")
            return 1
        delete_user(target["id"])
        print(f"Удалён администратор: {args.username}")
    elif args.command == "password":
        target = next((u for u in list_users() if u["username"] == args.username), None)
        if not target:
            print("Пользователь не найден")
            return 1
        set_password(target["id"], args.password)
        print(f"Пароль изменён: {args.username}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
