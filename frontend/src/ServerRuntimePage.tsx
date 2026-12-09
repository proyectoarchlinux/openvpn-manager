import { useCallback, useEffect, useState } from 'react';

type RuntimeStatus = {
  available: boolean;
  listener_protocol?: string | null;
  listener_port?: number | null;
  vpn_network?: string | null;
  listener_reconfiguration_ready?: boolean;
  active_clients?: number | null;
  pushed_dns_servers?: string[];
  pushed_routes?: string[];
  message?: string | null;
};

function ValueCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="server-runtime-value">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

export default function ServerRuntimePage() {
  const [runtime, setRuntime] = useState<RuntimeStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch('/api/server/runtime', {
        headers: { Accept: 'application/json' },
        cache: 'no-store',
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(typeof payload.detail === 'string' ? payload.detail : 'No se pudo consultar el servicio OpenVPN.');
      }
      setRuntime(payload as RuntimeStatus);
      setCheckedAt(new Date());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo consultar el servicio OpenVPN.');
      setRuntime(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 20000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const online = runtime?.available === true;
  const values = [
    { label: 'Protocolo', value: runtime?.listener_protocol?.toUpperCase() ?? '—' },
    { label: 'Puerto de escucha', value: runtime?.listener_port ? String(runtime.listener_port) : '—' },
    { label: 'Red VPN', value: runtime?.vpn_network ?? '—' },
    { label: 'Clientes conectados', value: runtime?.active_clients == null ? '—' : String(runtime.active_clients) },
  ];


  return (
    <section className="page-content server-runtime-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />SERVICIO VPN</div>
          <h1>Servidor VPN</h1>
          <p>Estado real del servicio OpenVPN y de sus conexiones.</p>
        </div>
        <span className={'server-runtime-pill ' + (online ? 'is-online' : runtime ? 'is-offline' : 'is-pending')}>
          <i aria-hidden="true" />
          {loading && !runtime ? 'CONSULTANDO' : online ? 'EN EJECUCIÓN' : 'NO DISPONIBLE'}
        </span>
      </div>

      <div className="server-runtime-layout">
        <article className="panel server-runtime-panel">
          <div className="panel-heading">
            <div>
              <span className="panel-kicker">ESTADO DEL SERVICIO</span>
              <h2>Servidor OpenVPN</h2>
            </div>
            <button type="button" className="server-runtime-refresh" onClick={() => void refresh()} disabled={loading}>
              {loading ? 'Actualizando…' : 'Actualizar estado'}
            </button>
          </div>

          <div className={'server-runtime-banner ' + (online ? 'is-online' : runtime ? 'is-offline' : '')} aria-live="polite">
            <span className="server-runtime-dot" aria-hidden="true" />
            <div>
              <strong>{online ? 'El servidor está escuchando' : loading && !runtime ? 'Consultando el servicio' : 'No se puede confirmar el servicio'}</strong>
              <p>{error || runtime?.message || (online ? 'El servicio OpenVPN responde a la comprobación.' : 'Comprueba que el contenedor Servidor OpenVPN esté iniciado.')}</p>
            </div>
          </div>

          <div className="server-runtime-values">
            {values.map((item) => <ValueCard key={item.label} label={item.label} value={item.value} />)}
          </div>

          <div className="server-runtime-details">
            <div>
              <span className="panel-kicker">DNS ENVIADOS A CLIENTES</span>
              <p>{runtime?.pushed_dns_servers?.length ? runtime.pushed_dns_servers.join(' · ') : 'Sin DNS publicados'}</p>
            </div>
            <div>
              <span className="panel-kicker">RUTAS ENVIADAS A CLIENTES</span>
              <p>{runtime?.pushed_routes?.length ? runtime.pushed_routes.join(' · ') : 'Sin rutas adicionales'}</p>
            </div>
          </div>

          <p className="server-runtime-updated">
            {checkedAt ? 'Última comprobación: ' + checkedAt.toLocaleTimeString() : 'Esperando la primera comprobación.'}
            {runtime?.listener_reconfiguration_ready === false ? ' · La aplicación de cambios de escucha no está disponible.' : ''}
          </p>
        </article>

        <aside className="panel server-runtime-side">
          <span className="panel-kicker">GESTIÓN</span>
          <h2>Configuración del servidor</h2>
          <p>El puerto, protocolo, redes, DNS, rutas y política de tráfico se configuran a continuación.</p>
          <div className="server-runtime-note">
            <span className="server-runtime-dot" aria-hidden="true" />
            <span>Estado actualizado directamente desde el servicio OpenVPN.</span>
          </div>
        </aside>

      </div>
    </section>
  );
}