import { useState } from 'react';
import type { FormEvent } from 'react';

export type PortalUser = { id: number; username: string; role: 'admin' | 'operator' | 'viewer' };
export type PortalSession = { user: PortalUser; csrf_token: string };

type Props = { setupRequired: boolean; onLogin: (session: PortalSession) => void };

export default function LoginPage({ setupRequired, onLogin }: Props) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    if (setupRequired && password !== confirmation) {
      setError('Las contraseñas no coinciden.');
      return;
    }

    setBusy(true);
    try {
      const endpoint = setupRequired ? '/api/auth/setup' : '/api/auth/login';
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ username, password }),
      });
      const body = await response.json();
      if (!response.ok) {
        const fallback = setupRequired ? 'No se pudo crear el administrador inicial.' : 'No se pudo iniciar sesión.';
        throw new Error(typeof body.detail === 'string' ? body.detail : fallback);
      }
      onLogin(body as PortalSession);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo completar la operación.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="access-screen">
      <section className="access-card">
        <div className="access-brand"><span className="brand-mark">O</span><span>OpenVPN Manager</span></div>
        {setupRequired ? (
          <>
            <p className="eyebrow">PRIMER ACCESO</p>
            <h1>Crear cuenta de administrador</h1>
            <p>Configura el usuario y la contraseña que utilizarás para administrar este portal. No hay una contraseña predeterminada.</p>
            <form className="access-form" onSubmit={submit}>
              <label>Usuario de administración<input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} minLength={3} maxLength={64} required /></label>
              <label>Contraseña nueva<input type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} minLength={12} maxLength={128} required /><span className="password-hint">Usa al menos 12 caracteres.</span></label>
              <label>Repite la contraseña<input type="password" autoComplete="new-password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} minLength={12} maxLength={128} required /></label>
              {error && <p className="form-error" role="alert">{error}</p>}
              <button className="primary-button" type="submit" disabled={busy}>{busy ? 'Creando cuenta…' : 'Crear administrador'}</button>
            </form>
          </>
        ) : (
          <>
            <p className="eyebrow">ACCESO SEGURO</p>
            <h1>Iniciar sesión</h1>
            <p>Usa tu cuenta de administración del portal.</p>
            <form className="access-form" onSubmit={submit}>
              <label>Usuario<input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required /></label>
              <label>Contraseña<input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>
              {error && <p className="form-error" role="alert">{error}</p>}
              <button className="primary-button" type="submit" disabled={busy}>{busy ? 'Comprobando…' : 'Entrar'}</button>
            </form>
          </>
        )}
        <div className="access-footnote">Entorno de desarrollo · sesión privada</div>
      </section>
    </main>
  );
}
