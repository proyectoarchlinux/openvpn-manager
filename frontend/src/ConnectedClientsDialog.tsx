import { useEffect, useRef, useState } from 'react';
import './ConnectedClientsDialog.css';

type Client = {
  profile_name: string;
  vpn_address?: string | null;
  source_address?: string | null;
  connected_since?: string | null;
};
type Runtime = { available?: boolean; active_clients?: number | null; connected_clients?: Client[] };

function connectionTime(value?: string | null) {
  if (!value) return 'No disponible';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('es-ES');
}

export default function ConnectedClientsDialog() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [runtime, setRuntime] = useState<Runtime | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    dialog.current?.showModal();
    let active = true;
    const controller = new AbortController();
    async function refresh() {
      try {
        const response = await fetch('/api/server/runtime', {
          headers: { Accept: 'application/json' }, cache: 'no-store', signal: controller.signal,
        });
        if (!response.ok) throw new Error('No se pudieron consultar las conexiones.');
        const data = await response.json() as Runtime;
        if (!data.available) throw new Error('El servicio OpenVPN no está disponible.');
        if (active) { setRuntime(data); setError(''); }
      } catch (reason) {
        if (active) {
          setRuntime(null);
          setError(reason instanceof Error ? reason.message : 'No se pudieron consultar las conexiones.');
        }
      }
    }
    void refresh();
    const timer = window.setInterval(() => { void refresh(); }, 10000);
    return () => { active = false; controller.abort(); window.clearInterval(timer); };
  }, [open]);

  function show() {
    setRuntime(null);
    setError('');
    setOpen(true);
  }

  return <>
    <button type="button" className="overview-connections-button" onClick={show}>Ver detalles</button>
    <dialog ref={dialog} className="overview-connections-dialog" aria-labelledby="connections-title"
      onClose={() => setOpen(false)}>
      <div className="connections-heading">
        <div>
          <div className="confirm-kicker"><span /> ESTADO EN TIEMPO REAL</div>
          <h2 id="connections-title">Clientes conectados</h2>
          <p>Perfiles con una sesión activa en OpenVPN.</p>
        </div>
        <button type="button" className="connections-close" aria-label="Cerrar detalles" onClick={() => dialog.current?.close()}>×</button>
      </div>
      {error ? <p className="connections-empty" role="alert">{error}</p>
        : !runtime ? <p className="connections-empty" role="status">Consultando conexiones…</p>
        : (runtime.connected_clients?.length ?? 0) > 0
          ? <div className="connections-list">{runtime.connected_clients!.map((client, index) =>
            <article className="connections-client" key={client.profile_name + ':' + (client.source_address ?? index)}>
              <div className="connections-client-title"><strong>{client.profile_name}</strong><span>Conectado</span></div>
              <dl>
                <div><dt>IP VPN</dt><dd>{client.vpn_address || 'No disponible'}</dd></div>
                <div><dt>Dirección de origen</dt><dd>{client.source_address || 'No disponible'}</dd></div>
                <div><dt>Conectado desde</dt><dd>{connectionTime(client.connected_since)}</dd></div>
              </dl>
            </article>)}</div>
          : <p className="connections-empty" role="status">{(runtime.active_clients ?? 0) > 0
            ? 'Hay conexiones activas, pero el servidor aún no ha proporcionado sus detalles.'
            : 'No hay perfiles conectados en este momento.'}</p>}
    </dialog>
  </>;
}
