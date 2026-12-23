import { useState } from 'react';
import type { FormEvent } from 'react';

export type PortalUser = { id: number; username: string; role: 'admin' | 'operator' | 'viewer' };
export type PortalSession = { user: PortalUser; csrf_token: string };

type ServerConfigDraft = {
  server_name: string;
  public_host: string;
  protocol: 'udp' | 'tcp';
  port: string;
  vpn_network: string;
  dns_servers: string;
  routes: string;
  internet_routing: 'split' | 'full_tunnel';
  authentication: 'certificate_only' | 'certificate_and_password';
};

type Props = { setupRequired: boolean; onLogin: (session: PortalSession, activationWarning?: string) => void };

const initialServerConfig: ServerConfigDraft = {
  server_name: 'Servidor VPN',
  public_host: '',
  protocol: 'udp',
  port: '1194',
  vpn_network: '10.8.0.0/24',
  dns_servers: '1.1.1.1\n9.9.9.9',
  routes: '',
  internet_routing: 'split',
  authentication: 'certificate_only',
};

function lines(value: string): string[] {
  return value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}

export default function LoginPage({ setupRequired, onLogin }: Props) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [setupToken, setSetupToken] = useState('');
  const [serverConfig, setServerConfig] = useState<ServerConfigDraft>(() => {
    const pageHost = window.location.hostname;
    const isLoopback = ['localhost', '127.0.0.1', '::1'].includes(pageHost);
    return { ...initialServerConfig, public_host: isLoopback ? '' : pageHost };
  });
  const [setupStep, setSetupStep] = useState(0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [busyPhase, setBusyPhase] = useState<'creating' | 'applying'>('creating');

  function updateServerConfig<K extends keyof ServerConfigDraft>(key: K, value: ServerConfigDraft[K]) {
    setServerConfig((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    if (setupRequired && setupStep < 2) {
      if (setupStep === 0 && password !== confirmation) {
        setError('Las contraseñas no coinciden.');
        return;
      }
      setSetupStep((step) => step + 1);
      return;
    }

    setBusy(true);
    setBusyPhase('creating');
    try {
      const endpoint = setupRequired ? '/api/auth/setup' : '/api/auth/login';
      const body = setupRequired
        ? {
            username,
            password,
            setup_token: setupToken.trim(),
            server_config: {
              ...serverConfig,
              port: Number(serverConfig.port),
              dns_servers: lines(serverConfig.dns_servers),
              routes: lines(serverConfig.routes),
            },
          }
        : { username, password };
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify(body),
      });
      const result = await response.json();
      if (!response.ok) {
        const fallback = setupRequired ? 'No se pudo completar la instalación inicial.' : 'No se pudo iniciar sesión.';
        const detail = typeof result.detail === 'string'
          ? result.detail
          : Array.isArray(result.detail) && typeof result.detail[0]?.msg === 'string'
            ? result.detail[0].msg
            : fallback;
        throw new Error(detail);
      }
      const session = result as PortalSession;
      let activationWarning: string | undefined;
      if (setupRequired) {
        setBusyPhase('applying');
        try {
          const applyResponse = await fetch('/api/server/config/apply', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'application/json',
              'X-CSRF-Token': session.csrf_token,
            },
            body: JSON.stringify({ confirm_disconnect: false }),
          });
          if (!applyResponse.ok) {
            const applyResult = await applyResponse.json().catch(() => null) as { detail?: unknown } | null;
            const detail = typeof applyResult?.detail === 'string'
              ? applyResult.detail
              : 'No se pudo confirmar la activación del servidor.';
            activationWarning = `La cuenta ya se creó, pero el servidor no aplicó la configuración inicial: ${detail}`;
          }
        } catch (reason) {
          const detail = reason instanceof Error ? ` ${reason.message}` : '';
          activationWarning = `La cuenta ya se creó, pero no se pudo confirmar la aplicación automática.${detail}`;
        }
      }
      onLogin(session, activationWarning);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo completar la operación.');
    } finally {
      setBusy(false);
    }
  }

  const steps = ['Acceso', 'Conexión', 'Red y perfiles'];

  return (
    <main className="access-screen">
      <section className={setupRequired ? 'access-card setup-card' : 'access-card'}>
        <div className="access-brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 48 48" fill="none" focusable="false">
              <path d="M24 7a17 17 0 1 1-0.01 0Z" stroke="#20b494" strokeWidth="2.7"/>
              <g fill="#a5e8bd" stroke="#102820" strokeWidth="1.2"><circle cx="24" cy="7" r="3.5"/><circle cx="9.3" cy="32.5" r="3.5"/><circle cx="38.7" cy="32.5" r="3.5"/></g>
              <path d="M19.5 22v-3a4.5 4.5 0 0 1 9 0v3" stroke="#a5e8bd" strokeWidth="2.7" strokeLinecap="round"/>
              <rect x="17" y="21" width="14" height="12" rx="2.5" fill="#a5e8bd"/>
              <path d="M24 25v3.5" stroke="#123b2d" strokeWidth="2.2" strokeLinecap="round"/>
            </svg>
          </span>
          <span>OpenVPN Manager</span>
        </div>

        {setupRequired ? (
          <>
            <p className="eyebrow">ASISTENTE DE INSTALACIÓN</p>
            <h1>Prepara tu servidor</h1>
            <p className="setup-intro">Crea la cuenta administradora y deja listos los valores iniciales para tus perfiles VPN.</p>
            <ol className="setup-progress" aria-label="Pasos de instalación">
              {steps.map((step, index) => (
                <li className={index === setupStep ? 'is-current' : index < setupStep ? 'is-complete' : ''} key={step}>
                  <span>{index < setupStep ? '✓' : index + 1}</span>{step}
                </li>
              ))}
            </ol>

            <form className="access-form setup-form" onSubmit={submit}>
              {setupStep === 0 && (
                <section className="setup-step">
                  <div>
                    <h2>Cuenta administradora</h2>
                    <p>Será la cuenta principal para administrar este portal. No hay una contraseña predeterminada.</p>
                  </div>
                  <label>Usuario de administración<input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} minLength={3} maxLength={64} required /></label>
                  <label>Código de instalación<input type="password" autoComplete="off" value={setupToken} onChange={(event) => setSetupToken(event.target.value)} maxLength={128} /><span className="field-hint">Copia el código mostrado al finalizar el script de preparación.</span></label>
                  <div className="setup-field-grid">
                    <label>Contraseña<input type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} minLength={12} maxLength={128} required /><span className="field-hint">Usa al menos 12 caracteres.</span></label>
                    <label>Repite la contraseña<input type="password" autoComplete="new-password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} minLength={12} maxLength={128} required /></label>
                  </div>
                </section>
              )}

              {setupStep === 1 && (
                <section className="setup-step">
                  <div>
                    <h2>Conexión del servidor</h2>
                    <p>Indica la dirección que usarán los perfiles. Se propone la dirección con la que abriste el portal; cámbiala si la VPN se alcanzará por otra IP o DNS.</p>
                  </div>
                  <div className="setup-field-grid">
                    <label>Nombre del servidor<input value={serverConfig.server_name} onChange={(event) => updateServerConfig('server_name', event.target.value)} maxLength={64} required /></label>
                    <label>Dirección pública o DNS<input required value={serverConfig.public_host} onChange={(event) => updateServerConfig('public_host', event.target.value)} maxLength={253} placeholder="IP o dominio alcanzable por los clientes" /></label>
                    <label>Protocolo<select value={serverConfig.protocol} onChange={(event) => updateServerConfig('protocol', event.target.value as ServerConfigDraft['protocol'])}><option value="udp">UDP · recomendado</option><option value="tcp">TCP</option></select></label>
                    <label>Puerto<input type="number" min={1} max={65535} value={serverConfig.port} onChange={(event) => updateServerConfig('port', event.target.value)} required /></label>
                  </div>
                </section>
              )}

              {setupStep === 2 && (
                <section className="setup-step">
                  <div>
                    <h2>Red y perfiles</h2>
                    <p>Estos valores se aplicarán al servicio OpenVPN al terminar. Después podrás cambiarlos desde Servidor VPN y decidir cuándo aplicarlos.</p>
                  </div>
                  <label>Red privada de la VPN<input value={serverConfig.vpn_network} onChange={(event) => updateServerConfig('vpn_network', event.target.value)} placeholder="10.8.0.0/24" required /><span className="field-hint">Escribe una red en formato CIDR.</span></label>
                  <div className="setup-field-grid">
                    <label>Servidores DNS<textarea rows={3} value={serverConfig.dns_servers} onChange={(event) => updateServerConfig('dns_servers', event.target.value)} placeholder="Una dirección IP por línea" /></label>
                    <label>Redes accesibles por VPN<textarea rows={3} value={serverConfig.routes} onChange={(event) => updateServerConfig('routes', event.target.value)} placeholder="Una red CIDR por línea; puedes dejarlo vacío" /></label>
                    <label>Salida a Internet<select value={serverConfig.internet_routing} onChange={(event) => updateServerConfig('internet_routing', event.target.value as ServerConfigDraft['internet_routing'])}><option value="split">Solo redes indicadas por VPN</option><option value="full_tunnel">Todo el tráfico por la VPN</option></select><span className="field-hint">La salida completa requiere configurar NAT y DNS en el servidor.</span></label>
                    <label>Autenticación del cliente<select value={serverConfig.authentication} onChange={(event) => updateServerConfig('authentication', event.target.value as ServerConfigDraft['authentication'])}><option value="certificate_only">Certificado</option><option value="certificate_and_password">Certificado y usuario/contraseña</option></select></label>
                  </div>
                </section>
              )}

              {error && <p className="form-error" role="alert">{error}</p>}
              <div className="setup-actions">
                {setupStep > 0 && <button className="secondary-button" type="button" disabled={busy} onClick={() => { setError(''); setSetupStep((step) => step - 1); }}>Atrás</button>}
                <button className="primary-button" type="submit" disabled={busy}>
                  {busy
                    ? busyPhase === 'applying' ? 'Aplicando configuración…' : 'Preparando…'
                    : setupStep < 2 ? 'Continuar' : 'Crear cuenta y aplicar'}
                </button>
              </div>
            </form>
            <div className="setup-notice"><strong>Qué ocurrirá al finalizar</strong><span>Se creará tu cuenta y se aplicará el puerto, protocolo, red y políticas iniciales al servicio OpenVPN. No se modificarán el router, el cortafuegos ni tu VPN doméstica.</span></div>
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
            <div className="access-footnote">Entorno privado · sesión segura</div>
          </>
        )}
      </section>
    <footer className="creator-footer"><a href="https://github.com/proyectoarchlinux" target="_blank" rel="noopener noreferrer">proyectoarchlinux</a><span> - Daniel Nogales Iglesias</span></footer>
    </main>
  );
}
