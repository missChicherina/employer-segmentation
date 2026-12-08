"""Generate a PBKDF2 password hash locally; do not store passwords in the project."""
from getpass import getpass
from security.access_v38 import hash_password


def main():
    one = getpass('Новый пароль (не менее 12 символов): ')
    two = getpass('Повтори пароль: ')
    if one != two:
        raise SystemExit('Пароли не совпадают.')
    print('\nСкопируй только хеш в .env:\n' + hash_password(one))


if __name__ == '__main__':
    main()
