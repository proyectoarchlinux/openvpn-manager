import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import ProjectSignature from './ProjectSignature';
import './ServerConfigPage.css';
import { useConfirm } from './ConfirmDialog';

type AuthenticationMode = 'certificate_only' | 'certificate_and_password';
type TlsMinimum = '1.2' | '1.3';
type DataCipher = 'AES-256-GCM' | 'AES-128-GCM' | 'CHACHA20-POLY1305';
const DATA_CIPHER_OPTIONS: DataCipher[] = ['AES-256-GCM', 'AES-128-GCM', 'CHACHA20-POLY1305'];
type ServerConfig = {
  server_name: string;
  public_host: string;
  protocol: 'udp' | 'tcp';
  port: number;
  vpn_network: string;
  dns_servers: string[];
  routes: string[];
  internet_routing: 'split' | 'full_tunnel'; authentication: AuthenticationMode;
  tls_min_version: TlsMinimum;
  data_ciphers: DataCipher[];
  connect_timeout: number;
  connect_retry_interval: number;
  connect_retry_max: number;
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
type Draft = Omit<ServerConfig, 'port' | 'dns_servers' | 'routes' | 'connect_timeout' | 'connect_retry_interval' | 'connect_retry_max'> & {
  port: string;
  dns_servers: string;
  routes: string;
  connect_timeout: string;
  connect_retry_interval: string;
  connect_retry_max: string;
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
  tls_min_version: '1.2',
  data_ciphers: ['AES-256-GCM', 'AES-128-GCM', 'CHACHA20-POLY1305'],
  connect_timeout: '120',
  connect_retry_interval: '5',
  connect_retry_max: '0',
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
    connect_timeout: String(config.connect_timeout ?? 120),
    connect_retry_interval: String(config.connect_retry_interval ?? 5),
    connect_retry_max: String(config.connect_retry_max ?? 0),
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
    tls_min_version: draft.tls_min_version,
    data_ciphers: draft.data_ciphers,
    connect_timeout: Number(draft.connect_timeout),
    connect_retry_interval: Number(draft.connect_retry_interval),
    connect_retry_max: Number(draft.connect_retry_max),
  };
}

type Props = { csrfToken: string; canEdit: boolean; embedded?: boolean; setupMode?: boolean; onSetupComplete?: () => void };

export default function ServerConfigPage({ csrfToken, canEdit, embedded = false, setupMode = false, onSetupComplete }: Props) {
  const confirm = useConfirm();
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
      if (setupMode) {
        setNotice('Configuración guardada. Aplicándola al servidor…');
        await applyConfiguration();
      } else {
        setNotice('Borrador guardado. Actívalo por separado para usarlo en perfiles nuevos.');
      }
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'No se pudo guardar el borrador.');
    } finally {
      setSaving(false);
    }
  }

  async function applyConfiguration() {
    const confirmDisconnect = (runtime?.active_clients ?? 0) > 0;
    const applyWillRestart = listenerWillChange;
    if ((confirmDisconnect || applyWillRestart) && !await confirm(
      setupMode
        ? 'Se aplicará la configuración inicial de OpenVPN. Si cambia el puerto, protocolo o red, el servicio se recreará y las conexiones activas deberán reconectarse. ¿Continuar?'
        : applyWillRestart
          ? 'Se recreará el OpenVPN de pruebas para aplicar el puerto, protocolo y red. Las conexiones activas se cortarán y deberán reconectarse. Los perfiles .ovpn ya emitidos no se actualizan automáticamente y pueden conservar valores anteriores. La VPN doméstica UDP 1194 y el portal web no se modifican. ¿Continuar?'
          : 'Hay clientes conectados. Aplicar esta política cortará temporalmente esas sesiones para aplicar DNS y rutas. ¿Continuar?'
    , { title: 'Aplicar configuración de OpenVPN', confirmLabel: 'Aplicar configuración', tone: 'warning' })) return;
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
      setNotice('Configuración aplicada al OpenVPN de pruebas. Los clientes recibirán los cambios de red al reconectarse.');
      const runtimeResponse = await fetch('/api/server/runtime', { headers: { Accept: 'application/json' } });
      if (runtimeResponse.ok) setRuntime((await runtimeResponse.json()) as ServerRuntimeStatus);
      if (setupMode) onSetupComplete?.();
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
  const policyApplied = draftMatchesActive && runtimePolicyMatchesActive;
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
          <span className="environment-pill"><span />SERVIDOR VPN</span>
        </section>
      ) : (
      <section className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />CONFIGURACIÓN DEL SERVIDOR</div>
          <h1>Servidor individual</h1>
          <p>Configura el listener y las opciones de red del servidor individual.</p>
        </div>
        <span className="environment-pill"><span />SERVIDOR VPN</span>
      </section>
      )}

      <div className={"config-layout" + (setupMode ? " is-initial-setup" : "")}>
        <form className="config-form" onSubmit={saveConfiguration}>
          <section className="panel config-panel">
            <div className="panel-heading">
              <div><span className="panel-kicker">01 · CONEXIÓN</span><h2>Datos del servidor</h2></div>
              <span className="config-step">Básico</span>
            </div>
            <p className="config-intro">Estos datos configuran el servicio VPN y los perfiles que se generarán.</p>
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
                <small>La aplicación puede recrear el servicio de pruebas para adoptar estos valores.</small>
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
            <div className="config-advanced-panel">
        <div className="config-advanced-heading">
          <strong>Opciones avanzadas del perfil</strong>
          <span>Se incluirán en perfiles nuevos y al volver a descargarlos. No reinician ni alteran el túnel VPN.</span>
        </div>
        <div className="config-advanced-grid">
          <label className="config-advanced-field">
            <span>Versión TLS mínima</span>
            <select value={draft.tls_min_version} onChange={(event) => update('tls_min_version', event.target.value as TlsMinimum)}>
              <option value="1.2">TLS 1.2 · compatible</option>
              <option value="1.3">TLS 1.3 · más estricto</option>
            </select>
            <small>TLS 1.2 mantiene mejor compatibilidad con clientes antiguos.</small>
          </label>
          <fieldset className="config-cipher-field">
            <legend>Cifrados de datos permitidos</legend>
            <div className="config-cipher-options">
              {DATA_CIPHER_OPTIONS.map((cipher) => {
                const selected = draft.data_ciphers.includes(cipher);
                return (
                  <label className="config-cipher-option" key={cipher}>
                    <input type="checkbox" checked={selected} disabled={selected && draft.data_ciphers.length === 1}
                      onChange={(event) => update('data_ciphers', event.target.checked
                        ? [...draft.data_ciphers, cipher]
                        : draft.data_ciphers.filter((item) => item !== cipher))} />
                    <span>{cipher}</span>
                  </label>
                );
              })}
            </div>
            <small>Al menos un cifrado debe coincidir con los admitidos por el servidor.</small>
          </fieldset>
          <label className="config-advanced-field">
            <span>Tiempo de conexión</span>
            <div className="config-number-input"><input type="number" min={5} max={120} step={1} value={draft.connect_timeout} onChange={(event) => update('connect_timeout', event.target.value)} /><span>segundos</span></div>
            <small>Tiempo máximo para establecer cada intento (5–120 s).</small>
          </label>
          <label className="config-advanced-field">
            <span>Intervalo entre reintentos</span>
            <div className="config-number-input"><input type="number" min={1} max={60} step={1} value={draft.connect_retry_interval} onChange={(event) => update('connect_retry_interval', event.target.value)} /><span>segundos</span></div>
            <small>Pausa entre intentos de conexión (1–60 s).</small>
          </label>
          <label className="config-advanced-field">
            <span>Intentos máximos</span>
            <div className="config-number-input"><input type="number" min={0} max={600} step={1} value={draft.connect_retry_max} onChange={(event) => update('connect_retry_max', event.target.value)} /><span>intentos</span></div>
            <small>Escribe 0 para reintentos ilimitados o un límite de 1–600.</small>
          </label>
        </div>
        <p className="config-advanced-footnote">Guarda el borrador y activa la configuración para usar estos valores al generar perfiles.</p>
      </div>
          </section>


          {error && <p className="config-feedback error" role="alert">{error}</p>}
          {notice && <p className="config-feedback success" role="status">{notice}</p>}
          <div className="config-actions">
            <span>{!canEdit ? 'Solo un administrador puede guardar la configuración' : loading ? 'Cargando borrador…' : saved ? 'Hay una configuración guardada' : 'Cambios pendientes de guardar'}</span>
            <button type="submit" disabled={loading || saving || applying || !canEdit}>{applying ? 'Aplicando…' : saving ? 'Guardando…' : setupMode ? 'Guardar y activar' : 'Guardar borrador'}</button>
          </div>
        </form>

        <aside className="panel config-summary">
          <div className="panel-heading">
            <div><span className="panel-kicker">ESTADO DEL SERVIDOR</span><h2>Servidor OpenVPN</h2></div>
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
            {!setupMode && <button
              className="config-apply-button"
              type="button"
              onClick={() => void applyConfiguration()}
              disabled={!canEdit || !saved || !runtime?.available || !draftFitsLab || policyApplied || applying}
            >
              {applying ? 'Aplicando…' : policyApplied ? 'Ya está aplicada' : 'Aplicar al servidor'}
            </button>}
            {!draftFitsLab && (
            <div className="config-runtime-warning" role="status">
              <strong>Este borrador todavía no se puede aplicar al servidor</strong>
              <p>Los valores guardados siguen siendo un borrador; no cambian el servicio ni los perfiles que ya existen.</p>
              <ul>
                {labCompatibilityIssues.map((issue) => <li key={issue}>{issue}</li>)}
              </ul>
              <p>En esta fase solo se aplican DNS, rutas y salida por Internet. Cambiar el protocolo, el puerto o la red requiere preparar la recreación controlada del contenedor.</p>
            </div>
          )}
          <p className="config-runtime-message">Aplicar puede recrear únicamente OpenVPN de pruebas para adoptar el puerto, protocolo, red y políticas guardadas. Si hay clientes conectados, confirma antes: deberán reconectarse. La VPN doméstica UDP 1194 y el portal web no se modifican.</p>
          </div>
          {error && <p className="config-feedback error" role="alert">{error}</p>}
          {notice && <p className="config-feedback success" role="status">{notice}</p>}
          <ul className="scope-list">
            <li><span />Aplicar envía DNS, rutas y salida de Internet al servidor VPN.</li>
            <li><span />Los clientes conectados deben reconectarse para recibirlos.</li>
            <li><span />La política anterior se conserva para poder revertir.</li>
          </ul>
          <div className="scope-note"><span className="note-dot" />Servicio OpenVPN activo</div>
        </aside>
      </div>

{!embedded && (
      <footer className="page-footer">
        <span>OpenVPN Manager <b>v0.1.0</b></span>
        <ProjectSignature />
      </footer>
      )}
    </div>
  );
}
