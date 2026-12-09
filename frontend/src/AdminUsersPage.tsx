
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { PortalUser } from './LoginPage';
import { useConfirm } from './ConfirmDialog';

type ManagedUser = PortalUser & { is_active: boolean; created_at: string };
type Props = { csrfToken: string; currentUser: PortalUser };

async function readError(response: Response, fallback: string) {
  try { const body = await response.json(); return body.detail || fallback; } catch { return fallback; }
}

export default function AdminUsersPage({ csrfToken, currentUser }: Props) {
  const confirm = useConfirm();
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showInitialPassword, setShowInitialPassword] = useState(false);
  const [role, setRole] = useState<PortalUser['role']>('operator');
  const [passwords, setPasswords] = useState<Record<number, string>>({});
  const [visiblePasswords, setVisiblePasswords] = useState<Record<number, boolean>>({});
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  async function load() {
    const userResponse = await fetch('/api/admin/users');
    if (!userResponse.ok) throw new Error(await readError(userResponse, 'No se pudieron cargar las cuentas.'));
    setUsers(await userResponse.json());
  }

  useEffect(() => { load().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Error al cargar.')); }, []);

  async function changeUser(user: ManagedUser, changes: { role?: PortalUser['role']; is_active?: boolean; password?: string }) {
    setError(''); setNotice('');
    const response = await fetch(`/api/admin/users/${user.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
      body: JSON.stringify(changes),
    });
    if (!response.ok) throw new Error(await readError(response, 'No se pudo actualizar la cuenta.'));
    await load();
    setNotice(`Se actualizaron los datos de ${user.username}.`);
  }

  async function deleteUser(user: ManagedUser) {
    const confirmed = await confirm(
      '¿Eliminar la cuenta "' + user.username + '"? Se cerrarán sus sesiones activas. La cuenta no podrá iniciar sesión y esta acción no se puede deshacer.', { title: 'Eliminar cuenta', confirmLabel: 'Eliminar cuenta', tone: 'danger' }
    );
    if (!confirmed) return;

    setError('');
    setNotice('');
    setBusy(true);
    try {
      const response = await fetch('/api/admin/users/' + user.id, {
        method: 'DELETE',
        headers: { 'X-CSRF-Token': csrfToken },
      });
      if (!response.ok) {
        throw new Error(await readError(response, 'No se pudo eliminar la cuenta.'));
      }

      setNotice('Se eliminó la cuenta ' + user.username + '.');
      try {
        await load();
      } catch {
        setError('La cuenta se eliminó, pero no se pudo actualizar la lista. Recarga la página.');
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo eliminar la cuenta.');
    } finally {
      setBusy(false);
    }
  }

  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setNotice(''); setBusy(true);
    try {
      if (!await confirm(`¿Crear la cuenta ${username.trim()} con el rol ${role}?`, { title: 'Crear cuenta', confirmLabel: 'Crear cuenta' })) return;
      const response = await fetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
        body: JSON.stringify({ username, password, role }),
      });
      if (!response.ok) throw new Error(await readError(response, 'No se pudo crear la cuenta.'));
      setUsername(''); setPassword(''); setRole('operator');
      setNotice('La cuenta se creó. La contraseña no se volverá a mostrar.');
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo crear la cuenta.'); }
    finally { setBusy(false); }
  }

  async function savePassword(user: ManagedUser) {
    const value = passwords[user.id] || '';
    if (value.length < 12) { setError('La contraseña nueva debe tener al menos 12 caracteres.'); return; }
    if (!await confirm(`¿Cambiar la contraseña de ${user.username}? Se cerrarán sus sesiones activas.`, { title: 'Cambiar contraseña', confirmLabel: 'Cambiar contraseña', tone: 'warning' })) return;
    try { await changeUser(user, { password: value }); setPasswords((current) => ({ ...current, [user.id]: '' })); setNotice(`Contraseña cambiada para ${user.username}.`); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo cambiar la contraseña.'); }
  }

  return (
    <div className="page-content admin-users-page">
      <section className="page-heading"><div><div className="eyebrow"><span className="eyebrow-line" aria-hidden="true" />CONTROL DE ACCESO</div><h1>Usuarios administradores</h1><p>Crea cuentas individuales, asigna permisos y revisa cambios de acceso.</p></div><span className="environment-pill">ADMIN</span></section>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="form-success" role="status">{notice}</p>}
      <section className="panel admin-create-panel">
        <div className="panel-heading"><div><span className="panel-kicker">NUEVO ACCESO</span><h2>Crear usuario</h2></div></div>
        <p>Asigna solo los permisos que necesita cada persona. Las contraseñas se guardan mediante hash y no se pueden consultar después.</p>
        <form className="admin-create-form" onSubmit={createUser}>
          <label>Usuario<input autoComplete="off" minLength={3} maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9._-]{2,63}" value={username} onChange={(event) => setUsername(event.target.value)} required /></label>
          <label>Contraseña inicial<div className="password-input-wrap"><input type={showInitialPassword ? 'text' : 'password'} autoComplete="new-password" minLength={12} maxLength={128} value={password} onChange={(event) => setPassword(event.target.value)} required /><button type="button" className="password-visibility-toggle" aria-label={showInitialPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'} title={showInitialPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'} onClick={() => setShowInitialPassword((current) => !current)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>{showInitialPassword && <path d="m3 3 18 18"/>}</svg></button></div></label>
          <label>Rol<select value={role} onChange={(event) => setRole(event.target.value as PortalUser['role'])}><option value="operator">Operador</option><option value="viewer">Solo lectura</option><option value="admin">Administrador</option></select></label>
          <button className="primary-button" type="submit" disabled={busy}>{busy ? 'Creando…' : 'Crear cuenta'}</button>
        </form>
        <p className="access-footnote">Administrador: configuración y usuarios. Operador: altas y bajas de clientes. Solo lectura: consulta.</p>
      </section>
      <section className="panel admin-users-panel">
        <div className="panel-heading"><div><span className="panel-kicker">CUENTAS</span><h2>Usuarios del portal</h2></div><span>{users.length} cuentas</span></div>
        <div className="admin-user-list">{users.map((user) => (
          <article className="admin-user-row" key={user.id}>
            <div className="admin-user-identity"><strong>{user.username}</strong><span>{user.username === currentUser.username ? 'Tu sesión' : `Creado ${new Date(user.created_at).toLocaleDateString('es-ES')}`}</span></div>
            <label className="compact-field">Rol<select value={user.role} onChange={async (event) => { const nextRole = event.target.value as PortalUser['role']; if (nextRole === 'admin' && !await confirm(`¿Dar permisos de administrador a ${user.username}?`, { title: 'Conceder rol de administrador', confirmLabel: 'Conceder permisos', tone: 'warning' })) return; changeUser(user, { role: nextRole }).catch((reason) => setError(reason.message)); }}><option value="admin">Administrador</option><option value="operator">Operador</option><option value="viewer">Solo lectura</option></select></label>
            <span className={user.is_active ? 'user-status active' : 'user-status'}>{user.is_active ? 'Activo' : 'Desactivado'}</span>
            <div className="admin-user-actions">
              <button type="button" className="secondary-button" disabled={user.username === currentUser.username || busy} title={user.username === currentUser.username ? 'No puedes desactivar tu propia cuenta.' : undefined} onClick={async () => { if (user.username === currentUser.username) return; if (!await confirm((user.is_active ? 'Desactivar' : 'Activar') + ' la cuenta ' + user.username + '?', { title: 'Cambiar estado de la cuenta', confirmLabel: 'Confirmar cambio', tone: 'warning' })) return; changeUser(user, { is_active: !user.is_active }).catch((reason) => setError(reason instanceof Error ? reason.message : 'No se pudo actualizar la cuenta.')); }}>
                {user.username === currentUser.username ? 'Cuenta actual' : user.is_active ? 'Desactivar' : 'Activar'}
              </button>
              {user.username !== currentUser.username && (
                <button type="button" className="danger-button" disabled={busy} onClick={() => deleteUser(user)}>
                  Eliminar
                </button>
              )}
            </div>
            <div className="password-reset"><div className="password-input-wrap"><input type={visiblePasswords[user.id] ? 'text' : 'password'} autoComplete="new-password" minLength={12} placeholder="Nueva contraseña (12+ caracteres)" value={passwords[user.id] || ''} onChange={(event) => setPasswords((current) => ({ ...current, [user.id]: event.target.value }))} /><button type="button" className="password-visibility-toggle" aria-label={visiblePasswords[user.id] ? 'Ocultar contraseña' : 'Mostrar contraseña'} title={visiblePasswords[user.id] ? 'Ocultar contraseña' : 'Mostrar contraseña'} onClick={() => setVisiblePasswords((current) => ({ ...current, [user.id]: !current[user.id] }))}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>{visiblePasswords[user.id] && <path d="m3 3 18 18"/>}</svg></button></div><button type="button" className="text-button" onClick={() => savePassword(user)}>Cambiar contraseña</button></div>
          </article>
        ))}</div>
      </section>
    </div>
  );
}
