import { useState } from 'react';
import type { FormEvent } from 'react';
import ProjectSignature from './ProjectSignature';

export type PortalUser = { id: number; username: string; role: 'admin' | 'operator' | 'viewer' };
export type PortalSession = { user: PortalUser; csrf_token: string };

type Props = { setupRequired: boolean; onLogin: (session: PortalSession) => void };

export default function LoginPage({ setupRequired, onLogin }: Props) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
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
        <div className="access-brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 48 48" focusable="false">
              <circle cx="24" cy="24" r="20" fill="#121a23" stroke="#f59e0b" strokeWidth="3.5" />
              <path d="M18 23v-4.5a6 6 0 0 1 12 0V23" fill="none" stroke="#58cfbb" strokeWidth="3" strokeLinecap="round" />
              <rect x="15" y="22" width="18" height="15" rx="4" fill="#58cfbb" />
              <circle cx="24" cy="28.5" r="1.8" fill="#10211d" />
              <path d="M24 30v3" stroke="#10211d" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
          </span>
          <span>OpenVPN Manager</span>
        </div>
        {setupRequired ? (
          <>
            <p className="eyebrow">PRIMER ACCESO</p>
            <h1>Crear cuenta de administrador</h1>
            <p>Crea la cuenta que administrará el portal. Después configurarás el servidor VPN y revisarás el acceso HTTPS.</p>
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
              <label>Contraseña<div className="password-input-wrap"><input type={showPassword ? 'text' : 'password'} autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /><button type="button" className="password-visibility-toggle" aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'} title={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'} onClick={() => setShowPassword((current) => !current)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6Z" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/><circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" strokeWidth="1.8"/>{showPassword && <path d="M3 3l18 18"/>}</svg></button></div></label>
              {error && <p className="form-error" role="alert">{error}</p>}
              <button className="primary-button" type="submit" disabled={busy}>{busy ? 'Comprobando…' : 'Entrar'}</button>
            </form>
          </>
        )}
        <div className="access-footnote">Acceso protegido · OpenVPN Manager</div>
        <ProjectSignature className="access-signature" />
      </section>
    </main>
  );
}
