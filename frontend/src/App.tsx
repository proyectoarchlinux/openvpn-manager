import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import './App.css';
import ServerConfigPage from './ServerConfigPage';
import AdminUsersPage from './AdminUsersPage';
import AuditPage from './AuditPage';
import LoginPage, { type PortalSession } from './LoginPage';

type ApiState = 'checking' | 'online' | 'offline';
type Page = 'overview' | 'clients' | 'settings' | 'users' | 'audit';
type ClientLoadState = 'idle' | 'loading' | 'ready' | 'error';
type ClientRecord = {
  id: string;
  name: string;
  state: 'registered';
  mode: 'development';
  created_at: string;
  username_auth_enabled: boolean;
  username: string | null;
};

type ClientEventRecord = {
  id: string;
  client_id: string;
  event_type: 'client.registered' | 'client.deleted' | 'client.profile_issued' | 'client.profile_revoked' | 'client.credentials_updated';
  actor: string;
  created_at: string;
  client_name?: string | null;
};

type ClientProfilePreview = {
  client_id: string;
  client_name: string;
  server_config_saved: boolean;
  server_name: string;
  public_host: string;
  port: number;
  protocol: 'udp' | 'tcp';
  vpn_network: string;
  dns_servers: string[];
  routes: string[];
  authentication: 'certificate_only' | 'certificate_and_password';
  certificate_status: 'not_issued' | 'active' | 'revoked';
  profile_available: boolean;
  blockers: string[];
};

async function apiErrorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === 'string') return body.detail;
  } catch {
    // Use the fallback for non-JSON responses.
  }
  return fallback;
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat('es-ES', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value));
}

function pageFromHash(): Page {
  if (window.location.hash === '#clients') return 'clients';
  if (window.location.hash === '#settings') return 'settings';
  if (window.location.hash === '#users') return 'users';
  if (window.location.hash === '#audit') return 'audit';
  return 'overview';
}

function App() {
  const [apiState, setApiState] = useState<ApiState>('checking');
  const [page, setPage] = useState<Page>(pageFromHash);
  const [authStatus, setAuthStatus] = useState<'loading' | 'login' | 'setup' | 'ready'>('loading');
  const [authSession, setAuthSession] = useState<PortalSession | null>(null);
  const csrfToken = authSession?.csrf_token ?? '';
  const currentUser = authSession?.user ?? { id: 0, username: '', role: 'viewer' as const };
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [clientLoadState, setClientLoadState] = useState<ClientLoadState>('idle');
  const [clientName, setClientName] = useState('');
  const [passwordAuthEnabled, setPasswordAuthEnabled] = useState(false);
  const [authUsername, setAuthUsername] = useState('');
  const [authPassword, setAuthPassword] = useState('');
  const [serverRequiresClientPassword, setServerRequiresClientPassword] = useState(false);
  const [clientConfigLoading, setClientConfigLoading] = useState(true);
  const [visibleClientCount, setVisibleClientCount] = useState(10);
  const [visibleDeletionCount, setVisibleDeletionCount] = useState(10);
  const [isSaving, setIsSaving] = useState(false);
  const [clientError, setClientError] = useState('');
  const [clientNotice, setClientNotice] = useState('');
  const [selectedClientId, setSelectedClientId] = useState<string | null>(null);
  const [clientDetail, setClientDetail] = useState<ClientRecord | null>(null);
  const [clientEvents, setClientEvents] = useState<ClientEventRecord[]>([]);
  const [clientProfilePreview, setClientProfilePreview] = useState<ClientProfilePreview | null>(null);
  const [clientProfileState, setClientProfileState] = useState<ClientLoadState>('idle');
  const [clientProfileError, setClientProfileError] = useState('');
  const [clientDeletionEvents, setClientDeletionEvents] = useState<ClientEventRecord[]>([]);
  const [clientDetailState, setClientDetailState] = useState<ClientLoadState>('idle');
  const [clientDetailError, setClientDetailError] = useState('');
  const [isDeletingClient, setIsDeletingClient] = useState(false);
  const [showCredentialForm, setShowCredentialForm] = useState(false);
  const [credentialUsername, setCredentialUsername] = useState('');
  const [credentialPassword, setCredentialPassword] = useState('');
  const [isUpdatingCredentials, setIsUpdatingCredentials] = useState(false);
  const [credentialError, setCredentialError] = useState('');
  const [credentialFeedback, setCredentialFeedback] = useState('');

  useEffect(() => {
    setShowCredentialForm(false);
    setCredentialPassword('');
    setCredentialError('');
    setCredentialFeedback('');
  }, [selectedClientId]);

  useEffect(() => {
    const syncPage = () => setPage(pageFromHash());
    window.addEventListener('hashchange', syncPage);
    return () => window.removeEventListener('hashchange', syncPage);
  }, []);

  useEffect(() => {
    let active = true;
    fetch('/api/auth/session').then(async (response) => {
      if (response.status === 428) { if (active) setAuthStatus('setup'); return; }
      if (!response.ok) { if (active) setAuthStatus('login'); return; }
      const session = (await response.json()) as PortalSession;
      if (active) { setAuthSession(session); setAuthStatus('ready'); }
    }).catch(() => { if (active) setAuthStatus('login'); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    fetch('/api/health', { headers: { Accept: 'application/json' } })
      .then((response) => {
        if (!response.ok) throw new Error('API request failed');
        return response.json();
      })
      .then(() => {
        if (active) setApiState('online');
      })
      .catch(() => {
        if (active) setApiState('offline');
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (page !== 'clients' || authStatus !== 'ready') return;
    let active = true;
    setClientConfigLoading(true);
    fetch('/api/server/config', { headers: { Accept: 'application/json' } })
      .then(async (response) => {
        if (!response.ok) throw new Error('No se pudo consultar la configuración.');
        return (await response.json()) as { config?: { authentication?: string } };
      })
      .then((state) => {
        if (!active) return;
        const required = state.config?.authentication === 'certificate_and_password';
        setServerRequiresClientPassword(required);
        setPasswordAuthEnabled(required);
        setClientConfigLoading(false);
      })
      .catch(() => {
        if (active) {
          setServerRequiresClientPassword(false);
          setClientConfigLoading(false);
        }
      });
    setClientLoadState('loading');
    setClientError('');
    fetch('/api/clients', { headers: { Accept: 'application/json' } })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(await apiErrorMessage(response, 'No se pudieron cargar los clientes.'));
        }
        return (await response.json()) as ClientRecord[];
      })
      .then((data) => {
        if (active) {
          setClients(data);
        setSelectedClientId((current) => current && data.some((client) => client.id === current) ? current : data[0]?.id ?? null);
          setClientLoadState('ready');
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setClientLoadState('error');
          setClientError(error instanceof Error ? error.message : 'No se pudieron cargar los clientes.');
        }
      });
    return () => {
      active = false;
    };
  }, [page, authStatus]);


  useEffect(() => {
    if (authStatus !== 'ready' || page !== 'clients' || !selectedClientId) {
      setClientProfilePreview(null);
      setClientProfileState('idle');
      setClientProfileError('');
      return;
    }
    let active = true;
    setClientProfileState('loading');
    setClientProfileError('');
    fetch('/api/clients/' + selectedClientId + '/profile-preview', {
      headers: { Accept: 'application/json' },
    })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(await apiErrorMessage(response, 'No se pudo cargar la vista previa del perfil.'));
        }
        return (await response.json()) as ClientProfilePreview;
      })
      .then((preview) => {
        if (active) {
          setClientProfilePreview(preview);
          setClientProfileState('ready');
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setClientProfileError(error instanceof Error ? error.message : 'No se pudo cargar la vista previa del perfil.');
          setClientProfileState('error');
        }
      });
    return () => { active = false; };
  }, [authStatus, page, selectedClientId]);

  useEffect(() => {
    if (authStatus !== 'ready' || page !== 'clients' || !selectedClientId) {
      setClientDetail(null);
      setClientEvents([]);
      setClientDetailState('idle');
      setClientDetailError('');
      return;
    }

    let active = true;
    setClientDetailState('loading');
    setClientDetailError('');

    async function loadClientDetail() {
      try {
        const [clientResponse, eventsResponse] = await Promise.all([
          fetch('/api/clients/' + selectedClientId, { headers: { Accept: 'application/json' } }),
          fetch('/api/clients/' + selectedClientId + '/events', { headers: { Accept: 'application/json' } }),
        ]);
        if (!clientResponse.ok) {
          throw new Error(await apiErrorMessage(clientResponse, 'No se pudo cargar el detalle.'));
        }
        if (!eventsResponse.ok) {
          throw new Error(await apiErrorMessage(eventsResponse, 'No se pudo cargar la actividad.'));
        }

        const detail = (await clientResponse.json()) as ClientRecord;
        const events = (await eventsResponse.json()) as ClientEventRecord[];
        if (active) {
          setClientDetail(detail);
          setCredentialUsername(detail.username ?? '');
          setClientEvents(events);
          setClientDetailState('ready');
        }
      } catch (error: unknown) {
        if (active) {
          setClientDetail(null);
          setClientEvents([]);
          setClientDetailError(error instanceof Error ? error.message : 'No se pudo cargar el detalle.');
          setClientDetailState('error');
        }
      }
    }

    void loadClientDetail();
    return () => {
      active = false;
    };
  }, [page, selectedClientId, authStatus]);

  async function handleCreateClient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = clientName.trim();
    if (!name) {
      setClientError('Escribe un nombre para continuar.');
      return;
    }
    const usePasswordAuth = passwordAuthEnabled || serverRequiresClientPassword;

    setIsSaving(true);
    setClientError('');
    setClientNotice('');
    try {
      const response = await fetch('/api/clients', {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          'X-CSRF-Token': csrfToken,
        },
        body: JSON.stringify({
          name,
          use_password_auth: usePasswordAuth,
          ...(usePasswordAuth ? { username: authUsername.trim(), password: authPassword } : {}),
        }),
      });
      if (!response.ok) {
        throw new Error(await apiErrorMessage(response, 'No se pudo guardar el registro.'));
      }
      const created = (await response.json()) as ClientRecord;
      setClients((current) => [created, ...current]);
      setSelectedClientId(created.id);
      setVisibleClientCount(10);
      setClientName('');
      setAuthUsername('');
      setAuthPassword('');
      setPasswordAuthEnabled(serverRequiresClientPassword);
      setClientNotice(
        usePasswordAuth
          ? 'Cliente creado. OpenVPN solicitará el usuario y la contraseña al conectar; el perfil no contiene la contraseña.'
          : 'Cliente de laboratorio creado. Descarga el perfil desde su ficha y guárdalo de forma segura.',
      );
    } catch (error: unknown) {
      setClientError(error instanceof Error ? error.message : 'No se pudo guardar el registro.');
    } finally {
      setIsSaving(false);
    }
  }

  useEffect(() => {
    if (authStatus !== 'ready') return;
    let active = true;
    fetch('/api/client-deletions', { headers: { Accept: 'application/json' } })
      .then(async (response) => {
        if (!response.ok) return [];
        return (await response.json()) as ClientEventRecord[];
      })
      .then((events) => {
        if (active) setClientDeletionEvents(events);
      })
      .catch(() => {
        if (active) setClientDeletionEvents([]);
      });
    return () => {
      active = false;
    };
  }, [authStatus]);

  async function handleDeleteClient(client: ClientRecord) {
    const confirmed = window.confirm(
      '¿Eliminar el registro de desarrollo de "' +
        client.name +
        '"? Se conservará su historial de auditoría. Se revocará el certificado, se retirará el perfil descargable y se desconectará la sesión activa si la hubiera.',
    );
    if (!confirmed) return;

    setIsDeletingClient(true);
    setClientDetailError('');
    try {
      const response = await fetch('/api/clients/' + encodeURIComponent(client.id), {
        method: 'DELETE',
        headers: { Accept: 'application/json', 'X-CSRF-Token': csrfToken },
      });
      if (!response.ok) {
        let message = 'No se pudo eliminar el registro.';
        try {
          const payload = (await response.json()) as { detail?: unknown };
          if (typeof payload.detail === 'string') message = payload.detail;
        } catch {
          // The server may not return a JSON error body.
        }
        throw new Error(message);
      }

      const deletionEvent = (await response.json()) as ClientEventRecord;
      setClientDeletionEvents((current) =>
        [deletionEvent, ...current.filter((event) => event.id !== deletionEvent.id)].slice(0, 50),
      );
      setClients((current) => current.filter((entry) => entry.id !== client.id));
      setSelectedClientId((current) => (current === client.id ? null : current));
      setClientDetail(null);
      setClientEvents([]);
      setClientDetailState('idle');
      setClientNotice('Registro de ' + client.name + ' eliminado. Auditoría conservada.');
    } catch (error) {
      setClientDetailError(
        error instanceof Error ? error.message : 'No se pudo eliminar el registro.',
      );
    } finally {
      setIsDeletingClient(false);
    }
  }

  function toggleCredentialForm() {
    setCredentialUsername(clientDetail?.username ?? '');
    setCredentialPassword('');
    setCredentialError('');
    setCredentialFeedback('');
    setShowCredentialForm((current) => !current);
  }

  async function handleUpdateClientCredentials(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!clientDetail) return;
    const username = credentialUsername.trim();
    if (!username) {
      setCredentialError('Escribe el usuario para la VPN.');
      return;
    }

    setIsUpdatingCredentials(true);
    setCredentialError('');
    setCredentialFeedback('');
    try {
      const response = await fetch(
        '/api/clients/' + encodeURIComponent(clientDetail.id) + '/credentials',
        {
          method: 'PUT',
          headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
            'X-CSRF-Token': csrfToken,
          },
          body: JSON.stringify({ username, password: credentialPassword }),
        },
      );
      if (!response.ok) {
        throw new Error(await apiErrorMessage(response, 'No se pudieron actualizar las credenciales.'));
      }
      const result = (await response.json()) as {
        client: ClientRecord;
        session_terminated: boolean | null;
      };
      setClientDetail(result.client);
      setClients((current) => current.map((client) =>
        client.id === result.client.id ? result.client : client,
      ));
      setClientProfilePreview((current) => current && current.client_id === result.client.id
        ? { ...current, authentication: 'certificate_and_password' }
        : current,
      );
      setCredentialUsername(result.client.username ?? username);
      setCredentialPassword('');
      setShowCredentialForm(false);
      let message = 'Credenciales actualizadas. Descarga de nuevo el perfil .ovpn para este cliente.';
      if (result.session_terminated === true) message += ' Se cerró su sesión VPN activa.';
      else if (result.session_terminated === false) message += ' No había una sesión activa.';
      else message += ' No se pudo confirmar el cierre de la sesión anterior.';
      setCredentialFeedback(message);
      try {
        const eventsResponse = await fetch(
          '/api/clients/' + encodeURIComponent(result.client.id) + '/events',
          { headers: { Accept: 'application/json' } },
        );
        if (eventsResponse.ok) setClientEvents((await eventsResponse.json()) as ClientEventRecord[]);
      } catch {
        // The credential update succeeded; the event list will refresh on next selection.
      }
    } catch (error: unknown) {
      setCredentialError(error instanceof Error ? error.message : 'No se pudieron actualizar las credenciales.');
    } finally {
      setIsUpdatingCredentials(false);
    }
  }

  const apiText = {
    checking: 'Comprobando API',
    online: 'API disponible',
    offline: 'API sin respuesta',
  }[apiState];
  const needsPasswordAuth = passwordAuthEnabled || serverRequiresClientPassword;
  const pageTitle = page === 'clients' ? 'Clientes' : page === 'settings' ? 'Configuración' : page === 'users' ? 'Usuarios' : page === 'audit' ? 'Auditoría' : 'Resumen';

  async function logout() {
    await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': csrfToken } });
    setAuthSession(null); setAuthStatus('login');
  }

  if (authStatus === 'loading') return <main className="auth-loading">Comprobando acceso seguro…</main>;
  if (authStatus !== 'ready' || !authSession) return <LoginPage setupRequired={authStatus === 'setup'} onLogin={(session) => { setAuthSession(session); setAuthStatus('ready'); }} />;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#overview" aria-label="OpenVPN Manager inicio">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 32 32" fill="none">
              <path d="M16 3 26 7v7c0 7-4.3 12.2-10 15-5.7-2.8-10-8-10-15V7l10-4Z" stroke="currentColor" strokeWidth="1.8" />
              <path d="m11.5 15.5 3 3 6-6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          <span className="brand-copy"><strong>OpenVPN</strong><small>MANAGER</small></span>
        </a>
        <div className="nav-caption">ESPACIO DE TRABAJO</div>
        <nav className="main-nav" aria-label="Navegación principal">
          <a className={page === 'overview' ? 'nav-link active' : 'nav-link'} href="#overview" aria-current={page === 'overview' ? 'page' : undefined}>
            <span className="nav-icon" aria-hidden="true">◫</span><span>Resumen</span>
          </a>
          <a className="nav-link disabled" href="#server" aria-disabled="true">
            <span className="nav-icon" aria-hidden="true">◇</span><span>Servidor VPN</span><small>Pronto</small>
          </a>
          <a className={page === 'clients' ? 'nav-link active' : 'nav-link'} href="#clients" aria-current={page === 'clients' ? 'page' : undefined}>
            <span className="nav-icon" aria-hidden="true">◎</span><span>Clientes</span>
          </a>
          <a className={page === 'settings' ? 'nav-link active' : 'nav-link'} href="#settings" aria-current={page === 'settings' ? 'page' : undefined}>
              <span className="nav-icon" aria-hidden="true">⚙</span><span>Configuración</span>
            </a>
          {currentUser.role === 'admin' && <a className={page === 'audit' ? 'nav-link active' : 'nav-link'} href="#audit" aria-current={page === 'audit' ? 'page' : undefined}><span className="nav-icon" aria-hidden="true">◷</span><span>Auditoría</span></a>}
          {currentUser.role === 'admin' && <a className={page === 'users' ? 'nav-link active' : 'nav-link'} href="#users" aria-current={page === 'users' ? 'page' : undefined}><span className="nav-icon" aria-hidden="true">♙</span><span>Usuarios</span></a>}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note"><span className="note-dot" />Entorno de desarrollo</div>
          <div className="user-card">
            <div className="user-avatar">{currentUser.username.slice(0, 1).toUpperCase()}</div>
            <div className="user-copy"><strong>{currentUser.username}</strong><span>{currentUser.role === 'admin' ? 'Administrador' : currentUser.role === 'operator' ? 'Operador' : 'Solo lectura'}</span></div>
            <button type="button" className="logout-button" onClick={() => void logout()}>Salir</button>
          </div>
        </div>
      </aside>

      <main className="main-content" id={page}>
        <header className="topbar">
          <div className="breadcrumbs"><span>OpenVPN Manager</span><b>/</b><strong>{pageTitle}</strong></div>
          <div className={'api-status ' + apiState}><span className="status-dot" />{apiText}</div>
        </header>

        {page === 'overview' ? (
          <OverviewPage apiState={apiState} apiText={apiText} />
        ) : page === 'clients' ? (
          <div className="page-content">
            <section className="page-heading">
              <div>
                <div className="eyebrow"><span className="eyebrow-line" />GESTIÓN DE CLIENTES</div>
                <h1>Clientes</h1>
                <p>Registra nombres de prueba para preparar la gestión de acceso.</p>
              </div>
              <span className="environment-pill"><span />DESARROLLO</span>
            </section>

            <section className="client-page">
              <article className="panel clients-panel">
                <div className="panel-heading">
                  <div><span className="panel-kicker">REGISTRO DE DESARROLLO</span><h2>Añadir cliente de prueba</h2></div>
                  <span className="development-badge">Solo desarrollo</span>
                </div>
                <p className="client-intro">Al crear el cliente se emiten un certificado y un perfil para el laboratorio aislado UDP 1195.</p>
                <form className="client-form" onSubmit={handleCreateClient}>
                  <div className="client-field">
                    <label htmlFor="client-name">Nombre del cliente</label>
                    <input
                      id="client-name"
                      name="name"
                      type="text"
                      placeholder="Ej.: portatil-daniel"
                      value={clientName}
                      maxLength={64}
                      autoComplete="off"
                      onChange={(event) => setClientName(event.target.value)}
                      required
                    />
                  </div>
                  <button className="client-submit" type="submit" disabled={isSaving || clientConfigLoading || clientName.trim().length === 0 || (needsPasswordAuth && (!authUsername.trim() || authPassword.length < 12)) || currentUser.role === 'viewer'}>
                    {isSaving ? 'Guardando…' : 'Crear perfil .ovpn'}
                  </button>
                </form>
                <div className="client-auth-option">
                  <label>
                    <input
                      type="checkbox"
                      checked={needsPasswordAuth}
                      disabled={serverRequiresClientPassword || clientConfigLoading || currentUser.role === 'viewer'}
                      onChange={(event) => setPasswordAuthEnabled(event.target.checked)}
                    />
                    <span>Exigir usuario y contraseña además del certificado</span>
                  </label>
                  <p>
                    {serverRequiresClientPassword
                      ? 'La configuración del servidor exige estas credenciales en todos los perfiles nuevos.'
                      : 'Opcional para este cliente. OpenVPN las pedirá al conectar; no se guardan dentro del archivo .ovpn.'}
                  </p>
                </div>
                {needsPasswordAuth && (
                  <div className="client-auth-fields">
                    <div className="client-field">
                      <label htmlFor="client-auth-username">Usuario para la VPN</label>
                      <input
                        id="client-auth-username"
                        name="username"
                        type="text"
                        value={authUsername}
                        maxLength={64}
                        autoComplete="username"
                        onChange={(event) => setAuthUsername(event.target.value)}
                        required
                      />
                    </div>
                    <div className="client-field">
                      <label htmlFor="client-auth-password">Contraseña para la VPN</label>
                      <input
                        id="client-auth-password"
                        name="password"
                        type="password"
                        value={authPassword}
                        minLength={12}
                        maxLength={128}
                        autoComplete="new-password"
                        onChange={(event) => setAuthPassword(event.target.value)}
                        required
                      />
                    </div>
                  </div>
                )}
                <p className="client-form-help">Máximo 64 caracteres. Emite certificado y perfil UDP 1195 para el laboratorio de pruebas. La contraseña debe tener entre 12 y 128 caracteres.</p>
                {clientError && clientLoadState !== 'error' && <p className="client-feedback error" role="alert">{clientError}</p>}
                {clientNotice && <p className="client-feedback success" role="status">{clientNotice}</p>}

                <div className="client-list-heading">
                  <div><span className="panel-kicker">REGISTROS LOCALES</span><h2>Clientes guardados</h2></div>
                  <span className="client-count" aria-label={clients.length + ' registros'}>{clients.length}</span>
                </div>
                {clientLoadState === 'loading' && <div className="client-empty">Cargando registros…</div>}
                {clientLoadState === 'error' && <div className="client-empty error" role="alert">{clientError || 'No se pudieron cargar los registros.'}</div>}
                {clientLoadState === 'ready' && clients.length === 0 && (
                  <div className="client-empty">
                    <span className="client-empty-icon" aria-hidden="true">◎</span>
                    <strong>Aún no hay registros</strong>
                    <span>Añade un nombre arriba para ver cómo aparece en la lista.</span>
                  </div>
                )}
                {clientLoadState === 'ready' && clients.length > 0 && (
                  <ul className="client-list" aria-live="polite">
                    {clients.slice(0, visibleClientCount).map((client) => (
                      <li
                  aria-current={selectedClientId === client.id ? 'true' : undefined}
                  className={selectedClientId === client.id ? 'client-row is-selected' : 'client-row'}
                  key={client.id}
                  onClick={() => setSelectedClientId(client.id)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault();
                      setSelectedClientId(client.id);
                    }
                  }}
                  role="button"
                  tabIndex={0}
                >
                        <div className="client-avatar" aria-hidden="true">{client.name.slice(0, 1).toUpperCase()}</div>
                        <div className="client-details">
                          <strong>{client.name}</strong>
                          <span>
                            Registrado {formatDate(client.created_at)} · ID {client.id.slice(0, 8)}
                            {client.username_auth_enabled ? ' · Usuario: ' + client.username : ''}
                          </span>
                        </div>
                        <span className="client-state">
                          {client.username_auth_enabled ? 'Certificado + usuario' : 'Registro local'}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {clients.length > visibleClientCount && (
                  <button
                    className="client-list-more"
                    type="button"
                    onClick={() => setVisibleClientCount((count) => Math.min(count + 10, clients.length))}
                  >
                    Ver más ({clients.length - visibleClientCount} restantes)
                  </button>
                )}
                      <section className="client-deletion-history" aria-labelledby="client-deletion-history-title">
          <h3 id="client-deletion-history-title">Bajas y revocaciones recientes</h3>
          {clientDeletionEvents.length === 0 ? (
            <p className="client-detail-muted">Todavía no hay bajas ni revocaciones registradas.</p>
          ) : (
            <ul className="client-event-list">
              {clientDeletionEvents.slice(0, visibleDeletionCount).map((event) => (
                <li key={event.id}>
                  <strong>{event.event_type === 'client.profile_revoked' ? 'Certificado revocado' : 'Cliente eliminado'}</strong>
                  <span>{event.client_name ?? 'Registro de desarrollo'}</span>
                  <span>{formatDate(event.created_at)} · {event.actor}</span>
                </li>
              ))}
            </ul>
          )}
          {clientDeletionEvents.length > visibleDeletionCount && (
            <button
              className="client-list-more"
              type="button"
              onClick={() => setVisibleDeletionCount((count) => Math.min(count + 10, clientDeletionEvents.length))}
            >
              Ver más ({clientDeletionEvents.length - visibleDeletionCount} restantes)
            </button>
          )}
          {visibleDeletionCount > 10 && (
            <button
              className="client-list-more"
              type="button"
              onClick={() => setVisibleDeletionCount(10)}
            >
              Mostrar menos
            </button>
          )}
        </section>

</article>

              <aside className="panel client-scope-panel">
                <div className="panel-heading">
                  <div><span className="panel-kicker">ALCANCE ACTUAL</span><h2>Datos de prueba</h2></div>
                  <span className="metric-icon violet">i</span>
                </div>
                <p className="scope-copy">Esta pantalla utiliza un archivo SQLite local para guardar los registros de desarrollo.</p>
                <ul className="scope-list">
                  <li><span />Los datos se guardan en SQLite local.</li>
                  <li><span />Permanecen guardados al reiniciar la API.</li>
                  <li><span />Se emiten certificados y perfiles solo en el laboratorio.</li>
                  <li><span />El laboratorio aislado escucha UDP en el puerto 1195.</li>
                </ul>
                <div className="scope-note"><span className="note-dot" />Entorno aislado de desarrollo</div>
            <section className="client-detail-card" aria-live="polite">
              <span className="client-detail-kicker">CLIENTE SELECCIONADO</span>
              <h3>Detalle del registro</h3>
              {clientDetailState === 'idle' && <p>Selecciona un cliente para consultar sus datos.</p>}
              {clientDetailState === 'loading' && <p>Cargando el detalle y la actividad...</p>}
              {clientDetailState === 'error' && <p className="client-detail-error" role="alert">{clientDetailError}</p>}
              {clientDetailState === 'ready' && clientDetail && (
                <>
                  <dl className="client-detail-meta">
                    <div><dt>Nombre</dt><dd>{clientDetail.name}</dd></div>
                    <div><dt>Estado</dt><dd>{clientProfilePreview?.certificate_status === 'active' ? 'Perfil de prueba activo' : clientProfilePreview?.certificate_status === 'revoked' ? 'Certificado revocado' : 'Sin certificado activo'}</dd></div>
                    <div><dt>Tipo</dt><dd>Desarrollo</dd></div>
                    <div><dt>Alta</dt><dd>{formatDate(clientDetail.created_at)}</dd></div>
                    <div><dt>Identificador</dt><dd>{clientDetail.id}</dd></div>
                  </dl>
                  <section className="client-credentials-card" aria-label="Credenciales de acceso VPN">
                    <div className="client-credentials-heading">
                      <div><span className="client-detail-kicker">ACCESO VPN</span><h4>Usuario y contraseña</h4></div>
                      <span className="client-credentials-status">{clientDetail.username_auth_enabled ? 'Activadas' : 'Solo certificado'}</span>
                    </div>
                    <p>{clientDetail.username_auth_enabled
                      ? 'Este cliente debe presentar usuario y contraseña además de su certificado.'
                      : 'Puedes añadir un usuario y una contraseña para exigir una segunda credencial al conectar.'}</p>
                    {clientDetail.username_auth_enabled && <p className="client-credentials-current">Usuario actual: <strong>{clientDetail.username}</strong></p>}
                    {currentUser.role !== 'viewer' && clientProfilePreview?.certificate_status === 'active' && (
                      <button className="client-credentials-button" type="button" onClick={toggleCredentialForm} aria-expanded={showCredentialForm}>
                        {showCredentialForm ? 'Cancelar' : clientDetail.username_auth_enabled ? 'Cambiar credenciales' : 'Añadir usuario y contraseña'}
                      </button>
                    )}
                    {showCredentialForm && (
                      <form className="client-credentials-form" onSubmit={(event) => void handleUpdateClientCredentials(event)}>
                        <label htmlFor="existing-client-vpn-username">Usuario VPN</label>
                        <input id="existing-client-vpn-username" name="vpn-username" type="text" autoComplete="username" maxLength={64} required value={credentialUsername} onChange={(event) => setCredentialUsername(event.target.value)} />
                        <label htmlFor="existing-client-vpn-password">Nueva contraseña VPN</label>
                        <input id="existing-client-vpn-password" name="vpn-password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required value={credentialPassword} onChange={(event) => setCredentialPassword(event.target.value)} />
                        <p>Debe tener entre 12 y 128 caracteres. Se guarda como hash en el laboratorio y no se incluye en el perfil .ovpn.</p>
                        <p>Al guardar se cerrará la sesión activa si está conectada. Después, descarga y vuelve a importar el perfil actualizado.</p>
                        {credentialError && <p className="client-credentials-error" role="alert">{credentialError}</p>}
                        <button className="client-credentials-button" type="submit" disabled={isUpdatingCredentials}>
                          {isUpdatingCredentials ? 'Guardando…' : 'Guardar credenciales'}
                        </button>
                      </form>
                    )}
                    {credentialFeedback && <p className="client-credentials-feedback" role="status">{credentialFeedback}</p>}
                  </section>
                  <section className="client-profile-preview" aria-label="Vista previa del perfil de conexion" aria-live="polite">
          <div className="client-profile-preview-header">
            <div><span className="client-detail-kicker">PERFIL .OVPN</span><h4>Configuracion prevista</h4></div>
            <span className="client-profile-status">{clientProfilePreview?.certificate_status === 'active' ? 'Perfil activo' : clientProfilePreview?.certificate_status === 'revoked' ? 'Revocado' : 'Pendiente de emitir'}</span>
          </div>
          {clientProfileState === 'loading' && <p className="client-detail-muted">Cargando parametros del perfil…</p>}
          {clientProfileState === 'error' && <p className="client-detail-error" role="alert">{clientProfileError}</p>}
          {clientProfileState === 'ready' && clientProfilePreview && (
            <>
              <dl className="client-profile-grid">
                <div><dt>Servidor</dt><dd>{clientProfilePreview.server_name}</dd></div>
                <div><dt>Direccion</dt><dd>{clientProfilePreview.public_host || 'Pendiente de configurar'}</dd></div>
                <div><dt>Transporte</dt><dd>{clientProfilePreview.protocol.toUpperCase()} · puerto {clientProfilePreview.port}</dd></div>
                <div><dt>Autenticacion</dt><dd>{clientProfilePreview.authentication === 'certificate_and_password' ? 'Certificado + usuario y contrasena' : 'Solo certificado'}</dd></div>
                <div><dt>DNS</dt><dd>{clientProfilePreview.dns_servers.length ? clientProfilePreview.dns_servers.join(', ') : 'Sin servidores DNS definidos'}</dd></div>
                <div><dt>Redes permitidas</dt><dd>{clientProfilePreview.routes.length ? clientProfilePreview.routes.join(', ') : 'Sin rutas adicionales'}</dd></div>
              </dl>
              <div className="client-profile-blockers">
                <strong>{clientProfilePreview.profile_available ? 'Perfil disponible' : 'Descarga .ovpn pendiente'}</strong>
                <ul>{clientProfilePreview.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul>
{clientProfilePreview.profile_available && currentUser.role !== 'viewer' && (
  <a className="client-profile-download" href={'/api/clients/' + clientProfilePreview.client_id + '/profile'}>
    Descargar perfil .ovpn
  </a>
)}
                <p>El archivo incluye clave privada: descárgalo y compártelo con cuidado. Los perfiles nuevos incluirán las rutas, DNS y salida de Internet guardados al emitirlos; los perfiles ya creados no cambian.</p>
              </div>
            </>
          )}
        </section>
        <div className="client-event-heading"><h4>Actividad registrada</h4></div>
                  {clientEvents.length === 0 ? (
                    <p className="client-detail-muted">Este registro es anterior al inicio de la auditoria; no hay eventos previos.</p>
                  ) : (
                    <ul className="client-event-list">
                      {clientEvents.map((event) => (
                        <li key={event.id}>
                          <strong>{event.event_type === 'client.deleted' ? 'Cliente eliminado' : event.event_type === 'client.profile_issued' ? 'Certificado y perfil emitidos' : event.event_type === 'client.profile_revoked' ? 'Certificado revocado' : event.event_type === 'client.credentials_updated' ? 'Credenciales VPN actualizadas' : 'Cliente registrado'}</strong>{event.client_name && <span>Cliente: {event.client_name}</span>}
                          <span>{formatDate(event.created_at)} · {event.actor === 'development' ? 'Entorno de desarrollo' : event.actor}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {clientDetail.mode === 'development' && (
            <button
              className="client-delete-button"
              type="button"
              disabled={isDeletingClient || currentUser.role === 'viewer'}
              onClick={() => void handleDeleteClient(clientDetail)}
            >
              {isDeletingClient ? 'Eliminando…' : 'Revocar y eliminar cliente'}
            </button>
          )}
          <p className="client-detail-note">El perfil incluye una clave privada: descárgalo y compártelo con cuidado. Esta prueba solo usa el laboratorio en UDP 1195.</p>
                </>
              )}
            </section>
              </aside>
            </section>

            <footer className="page-footer">
              <span>OpenVPN Manager <b>v0.1.0</b></span>
              <span><i />Prototipo local · laboratorio aislado UDP 1195</span>
            </footer>
          </div>
        ) : (
        page === 'users' ? (currentUser.role === 'admin' ? <AdminUsersPage csrfToken={csrfToken} currentUser={currentUser} /> : <div className="access-denied">Tu cuenta no tiene permiso para gestionar usuarios.</div>) : page === 'audit' ? (currentUser.role === 'admin' ? <AuditPage /> : <div className="access-denied">Tu cuenta no tiene permiso para consultar la auditoría.</div>) : <ServerConfigPage csrfToken={csrfToken} canEdit={currentUser.role === 'admin'} />
      )}
      </main>
    </div>
  );
}

function OverviewPage({ apiState, apiText }: { apiState: ApiState; apiText: string }) {
  return (
    <div className="page-content">
      <section className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />PANEL DE CONTROL</div>
          <h1>Resumen</h1>
          <p>Estado general del entorno de desarrollo OpenVPN Manager.</p>
        </div>
        <span className="environment-pill"><span />DESARROLLO</span>
      </section>
      <section className="metrics-grid" aria-label="Indicadores del entorno">
        <article className="metric-card">
          <div className="metric-top"><span>Servicio VPN</span><span className="metric-icon amber">◇</span></div>
          <div className="metric-value">No configurado</div>
          <div className="metric-foot"><span className="mini-dot amber-dot" />Pendiente de desarrollo</div>
        </article>
        <article className="metric-card">
          <div className="metric-top"><span>Perfiles</span><span className="metric-icon blue">▤</span></div>
          <div className="metric-value">—</div>
          <div className="metric-foot">La gestión aún no está implementada</div>
        </article>
        <article className="metric-card">
          <div className="metric-top"><span>Clientes conectados</span><span className="metric-icon violet">◎</span></div>
          <div className="metric-value">—</div>
          <div className="metric-foot">La consulta aún no está implementada</div>
        </article>
      </section>
      <section className="panels-grid">
        <article className="panel server-panel" id="server">
          <div className="panel-heading">
            <div><span className="panel-kicker">ESTADO DEL SISTEMA</span><h2>Servidor VPN</h2></div>
            <span className="pending-badge"><span />Sin configurar</span>
          </div>
          <div className="server-message">
            <div className="server-symbol" aria-hidden="true">
              <svg viewBox="0 0 48 48" fill="none"><rect x="9" y="9" width="30" height="12" rx="3" stroke="currentColor" strokeWidth="1.7" /><rect x="9" y="27" width="30" height="12" rx="3" stroke="currentColor" strokeWidth="1.7" /><circle cx="15" cy="15" r="1.6" fill="currentColor" /><circle cx="15" cy="33" r="1.6" fill="currentColor" /><path d="M21 15h12M21 33h12" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" /></svg>
            </div>
            <div>
              <h3>OpenVPN todavía no está configurado</h3>
              <p>Esta primera versión prepara la interfaz y la API. Aún no instala, modifica ni controla servicios VPN en esta máquina.</p>
            </div>
          </div>
          <div className="server-details">
            <div><span>Máquina</span><strong>ovpn-dev</strong></div>
            <div><span>Plataforma</span><strong>Debian 13</strong></div>
            <div><span>API</span><strong className={'api-value ' + apiState}><i />{apiText}</strong></div>
          </div>
        </article>
        <article className="panel activity-panel">
          <div className="panel-heading">
            <div><span className="panel-kicker">SEGUIMIENTO</span><h2>Actividad reciente</h2></div>
            <span className="activity-range">Ahora</span>
          </div>
          <div className="empty-state">
            <div className="empty-icon" aria-hidden="true">↗</div>
            <strong>Aún no hay actividad</strong>
            <p>Los eventos aparecerán aquí cuando implementemos la gestión del servidor.</p>
          </div>
        </article>
      </section>
      <footer className="page-footer">
        <span>OpenVPN Manager <b>v0.1.0</b></span>
        <span><i />Prototipo local · laboratorio aislado UDP 1195</span>
      </footer>
    </div>
  );
}

export default App;
