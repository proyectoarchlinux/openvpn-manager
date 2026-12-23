import { confirmAction } from './ConfirmDialog';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { PortalUser } from './LoginPage';
import './AdminUsersPage.css';

type ManagedUser = PortalUser & { is_active: boolean; created_at: string };
type Props = { csrfToken: string; currentUser: PortalUser };
type View = 'actions' | 'role' | 'password';
const roleLabels = { admin: 'Administrador', operator: 'Operador', viewer: 'Solo lectura' };

async function readError(response: Response, fallback: string): Promise<string> {
  try { const body = await response.json(); return typeof body.detail === 'string' ? body.detail : fallback; } catch { return fallback; }
}

function ActionIcon({ name }: { name: 'password' | 'role' | 'toggle' | 'delete' }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {name === 'password' && <><path d="M14 7a5 5 0 1 1-3.7 8.4L5 20.7H2.8v-2.2l5.3-5.3A5 5 0 0 1 14 7Z"/><circle cx="15.5" cy="10.5" r="1"/></>}
    {name === 'role' && <><circle cx="9" cy="7" r="3.5"/><path d="M2.5 20v-1a6.5 6.5 0 0 1 11-4.7M18 13v8m-4-4h8"/></>}
    {name === 'toggle' && <><circle cx="12" cy="12" r="9"/><path d="M9 8v8m6-8v8"/></>}
    {name === 'delete' && <path d="M4 7h16M9 7V4h6v3m3 0-1 14H7L6 7m4 4v6m4-6v6"/>}
  </svg>;
}

export default function AdminUsersPage({ csrfToken, currentUser }: Props) {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<PortalUser['role']>('operator');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [view, setView] = useState<View>('actions');
  const [nextRole, setNextRole] = useState<PortalUser['role']>('operator');
  const [newPassword, setNewPassword] = useState('');
  const [error, setError] = useState('');
  const [dialogError, setDialogError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const selected = users.find(user => user.id === selectedId);
  const lastAdmin = users.filter(user => user.role === 'admin' && user.is_active).length <= 1;

  async function load() {
    const response = await fetch('/api/admin/users');
    if (!response.ok) throw new Error(await readError(response, 'No se pudieron cargar las cuentas.'));
    setUsers(await response.json());
  }
  useEffect(() => { load().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Error al cargar.')); }, []);
  useEffect(() => {
    if (selectedId !== null && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [selectedId]);

  function close() { if (!busy) dialog.current?.close(); }
  function changeView(next: View) {
    setDialogError(''); setNewPassword(''); setView(next);
    if (selected) setNextRole(selected.role);
  }
  async function changeUser(user: ManagedUser, changes: { role?: PortalUser['role']; is_active?: boolean; password?: string }) {
    const response = await fetch('/api/admin/users/' + user.id, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
      body: JSON.stringify(changes),
    });
    if (!response.ok) throw new Error(await readError(response, 'No se pudo actualizar la cuenta.'));
  }
  async function runAction(action: () => Promise<void>, success: string) {
    if (busy) return;
    setBusy(true); setDialogError(''); setError(''); setNotice('');
    try {
      await action();
      dialog.current?.close();
      setNotice(success);
      await load();
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : 'No se pudo completar la acción.';
      if (dialog.current?.open) setDialogError(message); else setError(message);
    } finally { setBusy(false); }
  }
  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setNotice(''); setBusy(true);
    try {
      if (!await confirmAction('¿Crear la cuenta ' + username.trim() + ' con el rol ' + roleLabels[role] + '?')) return;
      const response = await fetch('/api/admin/users', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
        body: JSON.stringify({ username, password, role }),
      });
      if (!response.ok) throw new Error(await readError(response, 'No se pudo crear la cuenta.'));
      setUsername(''); setPassword(''); setRole('operator');
      setNotice('La cuenta se creó. La contraseña no se volverá a mostrar.');
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo crear la cuenta.'); }
    finally { setBusy(false); }
  }
  async function saveRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selected || busy || selected.role === nextRole) return;
    const user = selected;
    if (!await confirmAction('¿Cambiar el rol de ' + user.username + ' a ' + roleLabels[nextRole] + '?')) return;
    await runAction(() => changeUser(user, { role: nextRole }), 'Rol actualizado.');
  }
  async function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selected || busy || newPassword.length < 12 || newPassword.length > 128) return;
    const user = selected;
    if (!await confirmAction('¿Cambiar la contraseña de ' + user.username + '? Se cerrarán sus sesiones activas.')) return;
    await runAction(() => changeUser(user, { password: newPassword }), 'Contraseña actualizada.');
  }
  async function toggleUser() {
    if (!selected || busy) return;
    const user = selected;
    if (!await confirmAction('¿' + (user.is_active ? 'Desactivar' : 'Activar') + ' la cuenta ' + user.username + '?')) return;
    await runAction(() => changeUser(user, { is_active: !user.is_active }), user.is_active ? 'Cuenta desactivada.' : 'Cuenta activada.');
  }
  async function deleteUser() {
    if (!selected || busy || selected.id === currentUser.id || (selected.role === 'admin' && selected.is_active && lastAdmin)) return;
    const user = selected;
    if (!await confirmAction('¿Eliminar la cuenta ' + user.username + '? Se cerrarán sus sesiones activas. La acción quedará registrada en auditoría.')) return;
    await runAction(async () => {
      const response = await fetch('/api/admin/users/' + user.id, { method: 'DELETE', headers: { 'X-CSRF-Token': csrfToken } });
      if (!response.ok) throw new Error(await readError(response, 'No se pudo eliminar la cuenta.'));
    }, 'Cuenta eliminada.');
  }

  return <div className="page-content admin-users-page">
    <section className="page-heading"><div><div className="eyebrow"><span className="eyebrow-line" aria-hidden="true"/>CONTROL DE ACCESO</div><h1>Usuarios administradores</h1><p>Crea cuentas individuales, asigna permisos y revisa cambios de acceso.</p></div><span className="environment-pill">ADMIN</span></section>
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="form-success" role="status">{notice}</p>}
    <section className="panel admin-create-panel">
      <div className="panel-heading"><div><span className="panel-kicker">NUEVO ACCESO</span><h2>Crear usuario</h2></div></div>
      <p>Asigna solo los permisos que necesita cada persona. Las contraseñas se guardan mediante hash y no se pueden consultar después.</p>
      <form className="admin-create-form" onSubmit={createUser}>
        <label>Usuario<input autoComplete="off" minLength={3} maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9._-]{2,63}" value={username} onChange={event => setUsername(event.target.value)} required/></label>
        <label>Contraseña inicial<input type="password" autoComplete="new-password" minLength={12} maxLength={128} value={password} onChange={event => setPassword(event.target.value)} required/></label>
        <label>Rol<select value={role} onChange={event => setRole(event.target.value as PortalUser['role'])}><option value="operator">Operador</option><option value="viewer">Solo lectura</option><option value="admin">Administrador</option></select></label>
        <button className="primary-button" type="submit" disabled={busy}>{busy ? 'Procesando…' : 'Crear cuenta'}</button>
      </form>
      <p className="access-footnote">Administrador: configuración y usuarios. Operador: altas y bajas de clientes. Solo lectura: consulta.</p>
    </section>
    <section className="panel admin-users-panel">
      <div className="panel-heading"><div><span className="panel-kicker">CUENTAS</span><h2>Usuarios del portal</h2></div><span>{users.length} cuentas</span></div>
      <div className="managed-user-list">
        <div className="managed-user-heading" aria-hidden="true"><span>Usuario</span><span>Rol</span><span>Estado</span><span>Acción</span></div>
        {users.map(user => <article className="managed-user-row" key={user.id}>
          <div className="managed-user-name"><strong>{user.username}</strong><small>{user.id === currentUser.id ? 'Tu sesión' : 'Creado ' + new Date(user.created_at).toLocaleDateString('es-ES')}</small></div>
          <span className="managed-user-role">{roleLabels[user.role]}</span>
          <span className={'managed-user-status' + (user.is_active ? '' : ' off')}>{user.is_active ? 'Activo' : 'Desactivado'}</span>
          <button type="button" className="managed-user-open" onClick={() => { setView('actions'); setDialogError(''); setNewPassword(''); setNextRole(user.role); setSelectedId(user.id); }}>Administrar cuenta</button>
        </article>)}
      </div>
    </section>
    <dialog ref={dialog} className="manage-user-dialog" aria-labelledby="manage-user-title"
      onCancel={event => { if (busy) event.preventDefault(); }}
      onClose={() => { setSelectedId(null); setNewPassword(''); setDialogError(''); setView('actions'); }}>
      <header className="manage-user-header">
        <div><span className="panel-kicker">GESTIÓN DE USUARIOS</span><h2 id="manage-user-title">Administrar cuenta</h2>
          {selected && <p>{selected.username} · {roleLabels[selected.role]}{selected.id === currentUser.id ? ' · Tu sesión' : ''}</p>}
        </div>
        <button type="button" className="manage-user-close" aria-label="Cerrar ventana" disabled={busy} onClick={close}>×</button>
      </header>
      {selected && view === 'actions' && <div className="manage-user-actions">
        {([
          ['password', 'Cambiar contraseña', 'Define una nueva contraseña para la cuenta.'],
          ['role', 'Cambiar rol', 'Modifica los permisos del usuario.'],
          ['toggle', selected.is_active ? 'Desactivar cuenta' : 'Activar cuenta', selected.is_active ? 'Suspende el acceso a la cuenta.' : 'Restablece el acceso al portal.'],
          ['delete', 'Eliminar cuenta', 'Elimina la cuenta de forma permanente.'],
        ] as const).map(([key, title, description]) => <button key={key} type="button"
          className={'manage-user-action' + (key === 'delete' ? ' danger' : '')}
          disabled={busy || (key === 'delete' && (selected.id === currentUser.id || (selected.role === 'admin' && selected.is_active && lastAdmin)))}
          onClick={() => { if (key === 'password' || key === 'role') changeView(key); else if (key === 'toggle') void toggleUser(); else void deleteUser(); }}>
          <span className="manage-user-icon"><ActionIcon name={key}/></span><span><strong>{title}</strong><small>{description}</small></span><b aria-hidden="true">›</b>
        </button>)}
      </div>}
      {selected && view === 'role' && <form className="manage-user-form" onSubmit={saveRole}>
        <button type="button" className="manage-user-back" onClick={() => changeView('actions')}>← Volver a las acciones</button>
        <h3>Cambiar rol</h3><label>Rol<select value={nextRole} onChange={event => setNextRole(event.target.value as PortalUser['role'])}><option value="admin">Administrador</option><option value="operator">Operador</option><option value="viewer">Solo lectura</option></select></label>
        <button className="primary-button" disabled={busy || nextRole === selected.role}>Guardar rol</button>
      </form>}
      {selected && view === 'password' && <form className="manage-user-form" onSubmit={savePassword}>
        <button type="button" className="manage-user-back" onClick={() => changeView('actions')}>← Volver a las acciones</button>
        <h3>Cambiar contraseña</h3><label>Nueva contraseña<input type="password" autoComplete="new-password" minLength={12} maxLength={128} required value={newPassword} onChange={event => setNewPassword(event.target.value)}/></label>
        <button className="primary-button" disabled={busy}>Guardar contraseña</button>
      </form>}
      {dialogError && <p className="form-error" role="alert">{dialogError}</p>}
    </dialog>
  </div>;
}
