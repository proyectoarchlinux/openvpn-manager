import { confirmAction } from './ConfirmDialog';
import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import './MasterConnectivityPage.css';

type ConnectivityState = {
  enabled: boolean;
  site_name: string;
  master_url: string;
  instance_id: string;
  credential_ready: boolean;
  credential_created_at: string | null;
  last_contact_at: string | null;
  status: 'disabled' | 'needs_pairing' | 'connected' | 'awaiting_master' | string;
  protocol_version: number;
  custom_ca_configured?: boolean;
};
type PairingData = {
  schema: string;
  instance_id: string;
  site_name: string;
  master_url: string;
  protocol_version: number;
  connection_mode: string;
  token: string;
};
type Props = { csrfToken: string };

const statusLabels: Record<string, string> = {
  disabled: 'Deshabilitada',
  needs_pairing: 'Pendiente de emparejamiento',
  connected: 'Conectada al Master',
  awaiting_master: 'Esperando conexión del Master',
};

async function getError(response: Response, fallback: string) {
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === 'string') return body.detail;
  } catch { /* use fallback */ }
  return fallback;
}

function dateLabel(value: string | null) {
  if (!value) return 'Aún no conectado';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

export default function MasterConnectivityPage({ csrfToken }: Props) {
  const [state, setState] = useState<ConnectivityState | null>(null);
  const [siteName, setSiteName] = useState('');
  const [masterUrl, setMasterUrl] = useState('');
  const [enabled, setEnabled] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pairingData, setPairingData] = useState<PairingData | null>(null);
  const [copied, setCopied] = useState(false);
  const [caPem, setCaPem] = useState('');
  const [tlsResult, setTlsResult] = useState<{ ok: boolean; message: string } | null>(null);


  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch('/api/connectivity/master', { headers: { Accept: 'application/json' } });
      if (!response.ok) throw new Error(await getError(response, 'No se pudo cargar la conectividad con Master.'));
      const data = await response.json() as ConnectivityState;
      setState(data);
      setSiteName(data.site_name || '');
      setMasterUrl(data.master_url || '');
      setEnabled(data.enabled);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo cargar la conectividad con Master.');
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(''); setNotice('');
    try {
      const response = await fetch('/api/connectivity/master', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken, Accept: 'application/json' },
        body: JSON.stringify({ enabled, site_name: siteName.trim(), master_url: masterUrl.trim() }),
      });
      if (!response.ok) throw new Error(await getError(response, 'No se pudo guardar la configuración.'));
      setState(await response.json() as ConnectivityState);
      setTlsResult(null);
      setNotice('Configuración guardada.');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo guardar la configuración.'); }
    finally { setBusy(false); }
  }

  async function testConnection() {
    setBusy(true); setTlsResult(null); setError('');
    try {
      const response = await fetch('/api/connectivity/master/test', {
        method: 'POST', headers: { 'X-CSRF-Token': csrfToken, Accept: 'application/json' },
      });
      if (!response.ok) throw new Error(await getError(response, 'No se pudo comprobar HTTPS.'));
      setTlsResult(await response.json() as { ok: boolean; message: string });
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo comprobar HTTPS.'); }
    finally { setBusy(false); }
  }

  async function updateCa(remove = false) {
    if (remove && !await confirmAction('¿Retirar la CA privada del Master? La conexión podría dejar de funcionar.')) return;
    setBusy(true); setError(''); setNotice(''); setTlsResult(null);
    try {
      const response = await fetch('/api/connectivity/master/ca', {
        method: remove ? 'DELETE' : 'PUT',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken, Accept: 'application/json' },
        ...(remove ? {} : { body: JSON.stringify({ certificate_pem: caPem }) }),
      });
      if (!response.ok) throw new Error(await getError(response, 'No se pudo actualizar la CA.'));
      setState(await response.json() as ConnectivityState); setCaPem('');
      setNotice(remove ? 'CA privada retirada.' : 'CA privada guardada.');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo actualizar la CA.'); }
    finally { setBusy(false); }
  }

  async function createCredential() {
    setBusy(true); setError(''); setNotice('');
    try {
      const response = await fetch('/api/connectivity/master/credential', {
        method: 'POST', headers: { 'X-CSRF-Token': csrfToken, Accept: 'application/json' },
      });
      if (!response.ok) throw new Error(await getError(response, 'No se pudieron generar los datos de emparejamiento.'));
      const data = await response.json() as { pairing_data: PairingData };
      setPairingData(data.pairing_data);
      setCopied(false);
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudieron generar los datos de emparejamiento.'); }
    finally { setBusy(false); }
  }

  async function revokeCredential() {
    if (!await confirmAction('¿Revocar la credencial de esta sede? El Master dejará de poder comunicarse con ella hasta generar un nuevo emparejamiento.')) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const response = await fetch('/api/connectivity/master/credential', {
        method: 'DELETE', headers: { 'X-CSRF-Token': csrfToken, Accept: 'application/json' },
      });
      if (!response.ok) throw new Error(await getError(response, 'No se pudo revocar la credencial.'));
      setState(await response.json() as ConnectivityState);
      setEnabled(false);
      setNotice('Credencial revocada. La sede ya no acepta conexiones del Master.');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'No se pudo revocar la credencial.'); }
    finally { setBusy(false); }
  }

  async function copyPairing() {
    if (!pairingData) return;
    const value = JSON.stringify(pairingData, null, 2);
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      const field = document.createElement('textarea');
      field.value = value; field.style.position = 'fixed'; field.style.opacity = '0';
      document.body.appendChild(field); field.select();
      const ok = document.execCommand('copy'); field.remove();
      if (!ok) { setError('No se pudo copiar automáticamente. Selecciona y copia el bloque manualmente.'); return; }
    }
    setCopied(true);
  }

  function closePairing() { setPairingData(null); setCopied(false); }

  const label = statusLabels[state?.status ?? 'disabled'] ?? 'Estado desconocido';
  const statusClass = state?.status === 'connected' ? 'is-connected' : state?.status === 'disabled' ? 'is-disabled' : 'is-waiting';

  return <div className="page-content master-connectivity-page">
    <section className="page-heading">
      <div>
        <div className="eyebrow"><span className="eyebrow-line" />ADMINISTRACIÓN DE SEDES</div>
        <h2>Conectar con Master</h2>
        <p>Vincula esta sede individual con el panel Master mediante un canal HTTPS saliente.</p>
      </div>
      <span className={'environment-pill ' + statusClass}><span />{label}</span>
    </section>

    {error && <div className="master-feedback is-error" role="alert">{error}</div>}
    {notice && <div className="master-feedback is-success" role="status">{notice}</div>}

    <div className="master-connectivity-grid">
      <section className="panel master-connectivity-card">
        <div className="panel-heading"><div><span className="panel-kicker">ENLACE CON EL MASTER</span><h2>Datos de conexión</h2></div><span className="master-version">API v{state?.protocol_version ?? 1}</span></div>
        <p className="master-card-intro">El servidor individual inicia la conexión HTTPS. No hace falta abrir un puerto de administración entrante en esta sede.</p>
        {loading ? <div className="master-loading">Consultando la configuración…</div> : <form onSubmit={save} className="master-connectivity-form">
          <label className="master-field"><span>Nombre de esta sede</span><input value={siteName} onChange={(event) => setSiteName(event.target.value)} maxLength={64} required placeholder="Ej.: Sede central" /></label>
          <label className="master-field"><span>Dirección HTTPS del Master</span><input value={masterUrl} onChange={(event) => setMasterUrl(event.target.value)} maxLength={512} type="url" placeholder="https://master.ejemplo.com" /></label>
          <p className="master-field-help">Usa un nombre DNS o una IP incluidos en el certificado HTTPS del Master.</p>
          <label className="master-toggle"><input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} /><span><strong>Habilitar conectividad con Master</strong><small>La integración no cambia la configuración ni el funcionamiento local de OpenVPN.</small></span></label>
          <button className="master-button primary" type="submit" disabled={busy || loading}>{busy ? 'Guardando…' : 'Guardar configuración'}</button>
        </form>}
        <div className="master-tls-tools">
          <div className="master-tls-heading"><strong>Confianza HTTPS</strong><span>{state?.custom_ca_configured ? 'CA privada instalada' : 'Almacén del sistema'}</span></div>
          <p>Para un certificado público no hace falta importar nada. Si el Master usa una CA privada, instala aquí su certificado público PEM. El nombre o la IP deben figurar en el certificado del Master.</p>
          <label className="master-field"><span>Certificado público de la CA (PEM)</span>
            <input type="file" accept=".pem,.crt,.cer" disabled={busy} onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              if (file.size > 65536) { setError('La CA supera 64 KiB.'); return; }
              void file.text().then(setCaPem).catch(() => setError('No se pudo leer el archivo.'));
              event.target.value = '';
            }} />
            <textarea value={caPem} onChange={(event) => setCaPem(event.target.value)} placeholder="-----BEGIN CERTIFICATE-----" rows={4} maxLength={65536} />
          </label>
          <div className="master-actions">
            <button type="button" className="master-button secondary" disabled={busy || !caPem.trim()} onClick={() => void updateCa()}>Guardar CA</button>
            {state?.custom_ca_configured && <button type="button" className="master-button danger" disabled={busy} onClick={() => void updateCa(true)}>Retirar CA</button>}
            <button type="button" className="master-button secondary" disabled={busy || !state?.master_url} onClick={() => void testConnection()}>Probar HTTPS guardado</button>
          </div>
          {tlsResult && <div role="status" className={'master-feedback ' + (tlsResult.ok ? 'is-success' : 'is-error')}>{tlsResult.message}</div>}
        </div>
        <div className="master-security-note"><span className="master-note-dot" /><div><strong>Canal de administración seguro</strong><p>El Master y esta sede se comunicarán mediante HTTPS y credenciales revocables. Si el Master no está disponible, OpenVPN seguirá funcionando localmente.</p></div></div>
      </section>

      <div className="master-side-column">
        <section className="panel master-connectivity-card master-pairing-card">
          <div className="panel-heading"><div><span className="panel-kicker">EMPAREJAMIENTO</span><h2>Registrar esta sede</h2></div><span className={'master-status-pill ' + statusClass}><i />{label}</span></div>
          <p className="master-card-intro">Genera un bloque para copiarlo e importarlo en OpenVPN Manager Master. Incluye una credencial única para esta instalación.</p>
          <dl className="master-state-list">
            <div><dt>ID de instancia</dt><dd>{state?.instance_id ?? '—'}</dd></div>
            <div><dt>Credencial</dt><dd>{state?.credential_ready ? 'Activa' : 'No generada'}</dd></div>
            <div><dt>Último contacto</dt><dd>{dateLabel(state?.last_contact_at ?? null)}</dd></div>
          </dl>
          <div className="master-actions">
            <button type="button" className="master-button primary" onClick={() => void createCredential()} disabled={busy || loading || !state?.enabled || !state.master_url || !!state.credential_ready}>{busy ? 'Preparando…' : 'Generar datos de emparejamiento'}</button>
            {state?.credential_ready && <button type="button" className="master-button danger" onClick={() => void revokeCredential()} disabled={busy}>Revocar credencial</button>}
          </div>
          {!state?.enabled && <p className="master-field-help">Guarda y habilita primero la conexión HTTPS con el Master.</p>}
          {state?.credential_ready && <p className="master-field-help">La credencial ya se generó. Por seguridad, solo se muestra una vez; revócala para crear otra.</p>}
        </section>
        <aside className="master-network-note"><span className="master-note-dot" /><div><strong>Diseñada para varias redes</strong><p>El vínculo usa la salida HTTPS de la sede hacia el Master; el Master no necesita conocer la IP privada del servidor individual.</p></div></aside>
      </div>
    </div>

    {pairingData && <div className="master-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) closePairing(); }}>
      <section className="master-pairing-modal" role="dialog" aria-modal="true" aria-labelledby="master-pairing-title">
        <button type="button" className="master-modal-close" aria-label="Cerrar" onClick={closePairing}>×</button>
        <div className="eyebrow"><span className="eyebrow-line" />EMPAREJAMIENTO SEGURO</div>
        <h2 id="master-pairing-title">Datos para conectar con el Master</h2>
        <p className="master-card-intro">Copia este bloque y añádelo en OpenVPN Manager Master.</p>
        <div className="master-token-warning"><strong>Guarda el token ahora</strong><p>El token no se puede recuperar tras cerrar o recargar esta ventana. Si se pierde, revoca la credencial y genera una nueva.</p></div>
        <label className="master-pairing-label" htmlFor="master-pairing-json">Bloque de emparejamiento</label>
        <textarea id="master-pairing-json" value={JSON.stringify(pairingData, null, 2)} readOnly onFocus={(event) => event.currentTarget.select()} />
        <div className="master-modal-actions"><button type="button" className="master-button secondary" onClick={closePairing}>Cerrar</button><button type="button" className="master-button primary" onClick={() => void copyPairing()}>{copied ? 'Copiado' : 'Copiar bloque'}</button></div>
      </section>
    </div>}
  </div>;
}
