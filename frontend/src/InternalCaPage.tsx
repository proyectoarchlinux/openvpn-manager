import { useEffect, useState } from 'react';
import { confirmAction } from './ConfirmDialog';
import './InternalCaPage.css';

type CaInfo = { configured: boolean; fingerprint?: string; expires?: string };
type Issued = { certificate_pem: string; private_key_pem: string };

function downloadText(name: string, value: string) {
  const url = URL.createObjectURL(new Blob([value], { type: 'application/x-pem-file' }));
  const link = document.createElement('a');
  link.href = url; link.download = name; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export default function InternalCaPage({ csrfToken }: { csrfToken: string }) {
  const [info, setInfo] = useState<CaInfo | null>(null);
  const [names, setNames] = useState('');
  const [issued, setIssued] = useState<Issued | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function request(path: string, method = 'GET', body?: unknown) {
    const response = await fetch('/api/internal-ca' + path, {
      method, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }), cache: 'no-store',
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo completar la operación.');
    return data;
  }
  useEffect(() => { void request('').then(setInfo).catch(e => setError(e.message)); }, []);
  async function create() {
    if (!await confirmAction('¿Crear una CA interna en este servidor? La clave de firma quedará guardada aquí.')) return;
    setBusy(true); setError('');
    try { setInfo(await request('', 'POST')); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function issue() {
    const list = names.split(/[,\n]+/).map(x => x.trim()).filter(Boolean);
    if (!list.length) return;
    setBusy(true); setError('');
    try { setIssued(await request('/issue', 'POST', { names: list })); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <section className="page-content internal-ca-page">
    <header className="page-heading"><div><div className="eyebrow"><span className="eyebrow-line" />CERTIFICADOS INTERNOS</div>
      <h1>Autoridad certificadora</h1><p>Genera certificados HTTPS para servidores privados sin disponer de un dominio público.</p></div></header>
    {error && <div className="master-feedback is-error" role="alert">{error}</div>}
    <div className="internal-ca-grid">
      <article className="panel internal-ca-card"><div className="internal-ca-kicker">01 · AUTORIDAD</div>
        <h2>CA local</h2><p>La clave de firma permanece en este servidor. Comparte únicamente el certificado público con las sedes.</p>
        {info?.configured ? <><div className="internal-ca-status">CA disponible</div>
          <dl><dt>Huella SHA-256</dt><dd>{info.fingerprint}</dd><dt>Caducidad</dt><dd>{info.expires}</dd></dl>
          <a className="master-button secondary" href="/api/internal-ca/certificate">Descargar CA pública</a></>
          : <button className="master-button primary" disabled={busy || !info} onClick={() => void create()}>{busy ? 'Creando…' : 'Crear CA interna'}</button>}
      </article>
      <article className="panel internal-ca-card"><div className="internal-ca-kicker">02 · SERVIDOR HTTPS</div>
        <h2>Emitir certificado</h2><p>Introduce la IP o el nombre que se usará para acceder al servidor. Puedes añadir varios separados por comas.</p>
        <label className="master-field"><span>IP o nombres DNS</span><input value={names} onChange={e => setNames(e.target.value)} placeholder="192.0.2.10, servidor.example.com" maxLength={1024} /></label>
        <button className="master-button primary" disabled={busy || !info?.configured || !names.trim()} onClick={() => void issue()}>{busy ? 'Emitiendo…' : 'Generar certificado'}</button>
        <p>Después instala el certificado y su clave en HTTPS del servidor correspondiente. Importa la CA pública en Conexión Master de cada sede.</p>
      </article>
    </div>
    {issued && <div className="master-modal-backdrop"><section className="master-pairing-modal" role="dialog" aria-modal="true" aria-labelledby="issued-title">
      <h2 id="issued-title">Certificado generado</h2><div className="master-token-warning"><strong>Guarda la clave privada</strong><p>Solo se muestra ahora. Descárgala y guárdala de forma segura antes de cerrar.</p></div>
      <div className="internal-ca-actions">
        <button className="master-button secondary" onClick={() => downloadText('servidor-cadena.crt', issued.certificate_pem)}>Descargar certificado</button>
        <button className="master-button secondary" onClick={() => downloadText('servidor.key', issued.private_key_pem)}>Descargar clave privada</button>
        <button className="master-button primary" onClick={() => setIssued(null)}>Cerrar</button>
      </div>
    </section></div>}
  </section>;
}
