from getpass import getpass

from app.auth import create_initial_admin, has_users, initialize_auth_schema, normalize_username, validate_password


def main() -> None:
    initialize_auth_schema()
    if has_users():
        raise SystemExit('Ya existe una cuenta. Inicia sesión y gestiona las cuentas desde el panel.')
    try:
        username = normalize_username(input('Usuario administrador: '))
        password = validate_password(getpass('Contraseña (mínimo 12 caracteres): '))
        if password != getpass('Repite la contraseña: '):
            raise ValueError('Las contraseñas no coinciden.')
        create_initial_admin(username, password)
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
    print(f'Administrador {username} creado. Ya puedes iniciar sesión en el portal.')


if __name__ == '__main__':
    main()
