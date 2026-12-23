import { confirmAction } from './ConfirmDialog';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import './ServerConfigPage.css';

type AuthenticationMode = 'certificate_only' | 'certificate_and_password';
type ServerConfig = {
  server_name: string;
  public_host: string;
  protocol: 'udp' | 'tcp';
  port: number;
  vpn_network: string;
  dns_servers: string[];
  routes: string[];
  internet_routing: 'split' | 'full_tunnel'; authentication: AuthenticationMode;
};
type ServerConfigState = {
  config: ServerConfig;
  saved: boolean;
  updated_at: string | null;
  active_config: ServerConfig | null;
  applied_at: string | null;
  applied_by: string | null;
};
type ServerRuntimeStatus = {
  available: boolean;
  listener_reconfiguration_ready?: boolean;
  listener_protocol: string | null;
  listener_port: number | null;
  vpn_network: string | null;
  active_clients: number | null;
  pushed_dns_servers?: string[];
  pushed_routes?: string[];
  internet_routing?: 'split' | 'full_tunnel';
  openvpn_title: string | null;
  checked_at: string;
  message: string | null;
};
type Draft = Omit<ServerConfig, 'port' | 'dns_servers' | 'routes'> & {
  port: string;
  dns_servers: string;
  routes: string;
};

const initialDraft: Draft = {
  server_name: 'Servidor individual',
  public_host: '',
  protocol: 'udp',
  port: '1194',
  vpn_network: '',
  dns_servers: '',
  routes: '',
  internet_routing: 'split', authentication: 'certificate_only',
};

function formatDate(value: string): string {
  return new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

function lines(value: string): string[] {
  return value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}

async function apiError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail)) {
      const first = body.detail[0] as { msg?: unknown } | undefined;
      if (typeof first?.msg === 'string') return first.msg;
    }
  } catch {
    // Keep the user-facing fallback for non-JSON responses.
  }
  return fallback;
}

function toDraft(config: ServerConfig): Draft {
  return {
    ...config,
    port: String(config.port),
    dns_servers: config.dns_servers.join('\n'),
    routes: config.routes.join('\n'),
  };
}

function toServerConfig(draft: Draft): ServerConfig {
  return {
    server_name: draft.server_name,
    public_host: draft.public_host,
    protocol: draft.protocol,
    port: Number(draft.port),
    vpn_network: draft.vpn_network,
    dns_servers: lines(draft.dns_servers),
    routes: lines(draft.routes),
    internet_routing: draft.internet_routing,
    authentication: draft.authentication,
  };
}

type Props = { csrfToken: string; canEdit: boolean; embedded?: boolean };

export default function ServerConfigPage({ csrfToken, canEdit, embedded = false }: Props) {
  const [draft, setDraft] = useState<Draft>(initialDraft);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);
  const [activeConfig, setActiveConfig] = useState<ServerConfig | null>(null);
  const [appliedAt, setAppliedAt] = useState<string | null>(null);
  const [appliedBy, setAppliedBy] = useState<string | null>(null);
  const [runtime, setRuntime] = useState<ServerRuntimeStatus | null>(null);
  const [runtimeLoading, setRuntimeLoading] = useState(true);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    fetch('/api/server/config', { headers: { Accept: 'application/json' } })
      .then(async (response) => {
        if (!response.ok) throw new Error(await apiError(response, 'No se pudo cargar la configuración.'));
        return (await response.json()) as ServerConfigState;
      })
      .then((state) => {
        if (!active) return;
        setDraft(toDraft(state.config));
        setSaved(state.saved);
        setUpdatedAt(state.updated_at);
        setActiveConfig(state.active_config);
        setAppliedAt(state.applied_at);
        setAppliedBy(state.applied_by);
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : 'No se pudo cargar la configuración.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    fetch('/api/server/runtime', { headers: { Accept: 'application/json' } })
      .then(async (response) => {
        if (!response.ok) throw new Error('No se pudo consultar OpenVPN.');
        return (await response.json()) as ServerRuntimeStatus;
      })
      .then((state) => { if (active) setRuntime(state); })
      .catch(() => {
        if (active) setRuntime({
          available: false,
          listener_protocol: null,
          listener_port: null,
          vpn_network: null,
          active_clients: null,
          openvpn_title: null,
          checked_at: new Date().toISOString(),
          message: 'No se pudo consultar el servicio OpenVPN.',
        });
      })
      .finally(() => { if (active) setRuntimeLoading(false); });
    return () => { active = false; };
  }, []);

  function update<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setSaved(false);
    setNotice('');
  }

  async function saveConfiguration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch('/api/server/config', {
        method: 'PUT',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
        body: JSON.stringify({
          ...toServerConfig(draft),
        }),
      });
      if (!response.ok) throw new Error(await apiError(response, 'No se pudo guardar el borrador.'));
      const state = (await response.json()) as ServerConfigState;
      setDraft(toDraft(state.config));
      setSaved(state.saved);
      setUpdatedAt(state.updated_at);
      setActiveConfig(state.active_config);
      setAppliedAt(state.applied_at);
      setAppliedBy(state.applied_by);
      setNotice('Borrador guardado. Actívalo por separado para usarlo en perfiles nuevos.');
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'No se pudo guardar el borrador.');
    } finally {
      setSaving(false);
    }
  }

  async function applyConfiguration() {
    const confirmDisconnect = (runtime?.active_clients ?? 0) > 0;
    const applyWillRestart = listenerWillChange;
    if ((confirmDisconnect || applyWillRestart) && !await confirmAction(
      applyWillRestart
        ? 'Se reiniciará OpenVPN para aplicar el puerto, protocolo y red. Las conexiones activas se cortarán y deberán reconectarse. Los perfiles .ovpn ya emitidos no se actualizan automáticamente y pueden conservar valores anteriores. El portal web no se modifica. ¿Continuar?'
        : 'Hay clientes conectados al servidor. Aplicar esta política cortará temporalmente esas sesiones para aplicar DNS y rutas. ¿Continuar?'
    )) return;
    setApplying(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch('/api/server/config/apply', {
        method: 'POST',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
        body: JSON.stringify({ confirm_disconnect: confirmDisconnect }),
      });
      if (!response.ok) throw new Error(await apiError(response, 'No se pudo aplicar la configuración.'));
      const state = (await response.json()) as ServerConfigState;
      setActiveConfig(state.active_config);
      setAppliedAt(state.applied_at);
      setAppliedBy(state.applied_by);
      setNotice('Configuración aplicada a OpenVPN. Los clientes recibirán los cambios de red al reconectarse.');
      const runtimeResponse = await fetch('/api/server/runtime', { headers: { Accept: 'application/json' } });
      if (runtimeResponse.ok) setRuntime((await runtimeResponse.json()) as ServerRuntimeStatus);
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'No se pudo aplicar la configuración.');
    } finally {
      setApplying(false);
    }
  }

  const draftMatchesActive = activeConfig !== null && JSON.stringify(toServerConfig(draft)) === JSON.stringify(activeConfig);
  const runtimePolicyMatchesActive = activeConfig !== null && runtime !== null
    && JSON.stringify(activeConfig.dns_servers) === JSON.stringify(runtime.pushed_dns_servers ?? [])
    && JSON.stringify(activeConfig.routes) === JSON.stringify(runtime.pushed_routes ?? [])
    && activeConfig.internet_routing === runtime.internet_routing;
  const runtimeListenerMatchesActive = activeConfig !== null && runtime !== null
    && activeConfig.port === runtime.listener_port
    && activeConfig.protocol === runtime.listener_protocol
    && activeConfig.vpn_network === runtime.vpn_network;
  const policyApplied = draftMatchesActive && runtimePolicyMatchesActive && runtimeListenerMatchesActive;
  const labCompatibilityIssues: string[] = [];
  if (!draft.public_host.trim()) labCompatibilityIssues.push('Indica la dirección IP o el nombre DNS que usarán los perfiles.');
  const listenerWillChange = Boolean(runtime?.available) && (
    runtime?.listener_protocol !== draft.protocol
    || runtime?.listener_port !== Number(draft.port)
    || runtime?.vpn_network !== draft.vpn_network.trim()
  );
  if (listenerWillChange && runtime?.listener_reconfiguration_ready !== true) {
    labCompatibilityIssues.push('Falta instalar el servicio seguro para aplicar cambios de puerto, protocolo o red.');
  }
  if (draft.internet_routing === 'full_tunnel' && lines(draft.dns_servers).length === 0) {
    labCompatibilityIssues.push('La salida de Internet por la VPN necesita al menos un DNS.');
  }
      if (!runtimeLoading && !runtime?.available) {
      labCompatibilityIssues.push(runtime?.message || 'No se puede consultar el servicio OpenVPN.');
    }
const draftFitsLab = labCompatibilityIssues.length === 0;

  return (
    <div className={'page-content config-page' + (embedded ? ' config-page-embedded' : '')}>
      {embedded ? (
        <section className="config-embedded-heading">
          <div>
            <div className="eyebrow"><span className="eyebrow-line" />CONFIGURACIÓN DEL SERVIDOR</div>
            <h2>Servicio OpenVPN</h2>
            <p>Define el listener, la red VPN, el acceso de clientes y las políticas de tráfico.</p>
          </div>

        </section>
      ) : (
      <section className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />CONFIGURACIÓN DEL SERVIDOR</div>
          <h1>Servidor individual</h1>
          <p>Configura el listener y las opciones de red del servidor individual.</p>
        </div>

      </section>
      )}

      <div className="config-layout">
        <form className="config-form" onSubmit={saveConfiguration}>
          <section className="panel config-panel">
            <div className="panel-heading">
              <div><span className="panel-kicker">01 · CONEXIÓN</span><h2>Datos del servidor</h2></div>
              <span className="config-step">Básico</span>
            </div>
            <p className="config-intro">Estos datos configuran el listener y preparan los perfiles VPN.</p>
            <div className="config-fields">
              <label className="config-field">
                <span>Nombre</span>
                <input value={draft.server_name} maxLength={64} onChange={(event) => update('server_name', event.target.value)} required />
                <small>Nombre visible dentro del panel.</small>
              </label>
              <label className="config-field config-field-wide">
                <span>Dirección pública o DNS</span>
                <input value={draft.public_host} maxLength={253} placeholder="vpn.ejemplo.net o 192.0.2.10" onChange={(event) => update('public_host', event.target.value)} />
                <small>Se necesitará para generar perfiles de conexión.</small>
              </label>
              <label className="config-field">
                <span>Protocolo</span>
                <select value={draft.protocol} onChange={(event) => update('protocol', event.target.value as Draft['protocol'])}>
                  <option value="udp">UDP · recomendado para VPN</option>
                  <option value="tcp">TCP</option>
                </select>
                <small>UDP suele ofrecer mejor rendimiento; TCP puede ayudar en redes que bloquean UDP.</small>
              </label>
              <label className="config-field">
                <span>Puerto</span>
                <input type="number" min="1" max="65535" value={draft.port} onChange={(event) => update('port', event.target.value)} required />
                <small>Aplicar estos valores puede reiniciar el servicio VPN.</small>
              </label>
            </div>
          </section>

          <section className="panel config-panel">
            <div className="panel-heading">
              <div><span className="panel-kicker">02 · RED</span><h2>Direcciones y acceso</h2></div>
              <span className="config-step">Opcional en el borrador</span>
            </div>
            <div className="config-fields">
              <label className="config-field config-field-wide">
                <span>Red privada de la VPN</span>
                <input value={draft.vpn_network} placeholder="10.8.0.0/24" onChange={(event) => update('vpn_network', event.target.value)} />
                <small>Escribe la red en formato CIDR. La validaremos para evitar errores de formato.</small>
              </label>
              <label className="config-field">
                <span>Servidores DNS</span>
                <textarea rows={3} value={draft.dns_servers} placeholder={'1.1.1.1\n9.9.9.9'} onChange={(event) => update('dns_servers', event.target.value)} />
                <small>Una dirección IP por línea.</small>
              </label>
              <label className="config-field">
                <span>Rutas accesibles por VPN</span>
                <textarea rows={3} value={draft.routes} placeholder={'192.168.10.0/24\n192.168.20.0/24'} onChange={(event) => update('routes', event.target.value)} />
                <small>Una red CIDR por línea; se pueden dejar vacías.</small>
</label>
<label className="config-field config-field-wide">
  <span>Salida de Internet</span>
  <select value={draft.internet_routing} onChange={(event) => update('internet_routing', event.target.value as Draft['internet_routing'])}>
    <option value="split">Internet por la conexión habitual</option>
    <option value="full_tunnel">Internet a través de la VPN</option>
  </select>
  <small>En el primer modo, solo las redes indicadas usan la VPN. El modo de Internet por VPN requiere reenvío, NAT y DNS configurados en el servidor.</small>
              </label>
            </div>
          </section>

          <section className="panel config-panel">
            <div className="panel-heading">
              <div><span className="panel-kicker">03 · AUTENTICACIÓN</span><h2>Cómo se validarán los clientes</h2></div>
              <span className="config-step">Política</span>
            </div>
            <label className="config-field">
              <span>Método de acceso</span>
              <select value={draft.authentication} onChange={(event) => update('authentication', event.target.value as AuthenticationMode)}>
                <option value="certificate_only">Certificado individual</option>
                <option value="certificate_and_password">Certificado y usuario/contraseña</option>
              </select>
              <small>Esta opción será obligatoria para los clientes nuevos. Con certificado individual puedes activar usuario y contraseña solo en los clientes que elijas.</small>
            </label>
            <div className="config-advanced-note">
              <strong>Opciones avanzadas</strong>
              <span>Ampliaremos el catálogo con parámetros compatibles y validados para la versión elegida de OpenVPN. Cada perfil tendrá vista previa antes de descargarlo.</span>
            </div>
          </section>


          {error && <p className="config-feedback error" role="alert">{error}</p>}
          {notice && <p className="config-feedback success" role="status">{notice}</p>}
          <div className="config-actions">
            <span>{!canEdit ? 'Solo un administrador puede guardar la configuración' : loading ? 'Cargando borrador…' : saved ? 'Hay una configuración guardada' : 'Cambios pendientes de guardar'}</span>
            <button type="submit" disabled={loading || saving || !canEdit}>{saving ? 'Guardando…' : 'Guardar borrador'}</button>
          </div>
        </form>

        <aside className="panel config-summary">
          <div className="panel-heading">
            <div><span className="panel-kicker">ESTADO DEL SERVIDOR</span><h2>Servicio OpenVPN</h2></div>
            <span className="metric-icon violet">i</span>
          </div>
          {updatedAt && <p className="config-updated">Último borrador guardado: {formatDate(updatedAt)}</p>}
          <div className="config-runtime-status">
            <span className={runtime?.available ? 'config-status-dot saved' : 'config-status-dot'} />
            {runtimeLoading ? 'Consultando servicio…' : runtime?.available ? 'OpenVPN en ejecución' : 'Servicio no disponible'}
          </div>
          {runtime?.available ? (
            <dl className="config-runtime-grid">
              <div><dt>Listener real</dt><dd>{runtime.listener_protocol?.toUpperCase()} · puerto {runtime.listener_port}</dd></div>
              <div><dt>Red VPN real</dt><dd>{runtime.vpn_network}</dd></div>
              <div><dt>Clientes conectados</dt><dd>{runtime.active_clients}</dd></div>
            </dl>
          ) : <p className="config-runtime-message">{runtime?.message ?? 'Esperando respuesta del servicio.'}</p>}
          {runtime?.openvpn_title && <p className="config-updated">{runtime.openvpn_title}</p>}
          <div className="config-policy-block">
            <span className="panel-kicker">POLÍTICA PARA PERFILES NUEVOS</span>
            <div className={"config-status" + (policyApplied ? " is-applied" : "")}><span className={activeConfig ? 'config-status-dot saved' : 'config-status-dot'} />{policyApplied ? 'Política aplicada al servidor' : activeConfig && draftMatchesActive ? 'Pendiente de aplicar al servidor' : activeConfig ? 'Hay cambios pendientes de activar' : 'Sin política activa'}</div>
            {appliedAt && <p className="config-updated">Activa desde {formatDate(appliedAt)}{appliedBy ? ` · ${appliedBy}` : ''}</p>}
            {activeConfig && <p className="config-policy-summary">{activeConfig.protocol.toUpperCase()} {activeConfig.port} · {activeConfig.internet_routing === 'full_tunnel' ? 'Internet por VPN' : 'rutas seleccionadas'} · {activeConfig.authentication === 'certificate_and_password' ? 'certificado y contraseña' : 'certificado'}</p>}
            <button
              className="config-apply-button"
              type="button"
              onClick={() => void applyConfiguration()}
              disabled={!canEdit || !saved || !runtime?.available || !draftFitsLab || policyApplied || applying}
            >
              {applying ? 'Aplicando…' : policyApplied ? 'Ya está aplicada' : 'Aplicar al servidor'}
            </button>
            {!draftFitsLab && (
            <div className="config-runtime-warning" role="status">
              <strong>Este borrador todavía no se puede aplicar</strong>
              <p>Los valores guardados siguen siendo un borrador; no cambian el servicio ni los perfiles que ya existen.</p>
              <ul>
                {labCompatibilityIssues.map((issue) => <li key={issue}>{issue}</li>)}
              </ul>
              <p>El servicio valida que la red no se solape con la LAN y que el puerto este libre. Al cambiar puerto, protocolo o red, se recrea el servicio VPN y los clientes tendrán que reconectarse.</p>
            </div>
          )}
          <p className="config-runtime-message">Aplicar cambios de puerto, protocolo o red puede reiniciar OpenVPN. Los clientes conectados deberán reconectarse.</p>
          </div>
          {error && <p className="config-feedback error" role="alert">{error}</p>}
          {notice && <p className="config-feedback success" role="status">{notice}</p>}


        </aside>
      </div>

{!embedded && (
      <footer className="page-footer">
        <span>OpenVPN Manager <b>v0.2.0</b></span>

      </footer>
      )}
    </div>
  );
}
