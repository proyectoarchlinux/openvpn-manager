import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'
import './PortalSettingsPage.css'
import { useConfirm } from './ConfirmDialog'

type CertificateInfo = {
  subject: string
  issuer: string
  not_before: string
  not_after: string
  fingerprint_sha256: string
}

type TlsStatus = { https_enabled: boolean; https_port?: number; certificate: CertificateInfo }
type ApiError = { detail?: string }
type ApplyResult = { certificate?: CertificateInfo; https_port?: number; backup_id?: string }

function formatDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

async function readJson(response: Response) {
  return response.json().catch(() => ({})) as Promise<ApiError & ApplyResult & Partial<TlsStatus>>
}

function errorText(payload: ApiError, fallback: string) {
  return typeof payload.detail === 'string' ? payload.detail : fallback
}

export default function PortalSettingsPage({ csrfToken, setupMode = false, onSetupComplete }: { csrfToken: string; setupMode?: boolean; onSetupComplete?: () => void }) {
  const confirm = useConfirm();
  const [status, setStatus] = useState<TlsStatus | null>(null)
  const [certificatePem, setCertificatePem] = useState('')
  const [privateKeyPem, setPrivateKeyPem] = useState('')
  const [showPrivateKey, setShowPrivateKey] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const certificateFile = useRef<HTMLInputElement>(null)
  const privateKeyFile = useRef<HTMLInputElement>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const response = await fetch('/api/settings/ssl', { headers: { Accept: 'application/json' }, cache: 'no-store', credentials: 'same-origin' })
      const payload = await readJson(response)
      if (!response.ok) throw new Error(errorText(payload, 'No se pudo consultar el certificado activo.'))
      setStatus(payload as TlsStatus)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo consultar el certificado activo.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  async function loadFile(event: ChangeEvent<HTMLInputElement>, update: (value: string) => void) {
    const file = event.target.files?.[0]
    if (!file) return
    if (file.size > 1_048_576) {
      setError('El archivo supera el límite de 1 MB.')
      event.target.value = ''
      return
    }
    try {
      update(await file.text())
      setError('')
      setNotice('')
    } catch {
      setError('No se pudo leer el archivo seleccionado.')
    }
  }

  async function applyCertificate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setNotice('')
    if (!certificatePem.trim() || !privateKeyPem.trim()) {
      setError('Añade el certificado y su clave privada antes de continuar.')
      return
    }
    const accepted = await confirm('Se reemplazará el certificado HTTPS activo y Nginx se recargará. Si la comprobación falla, el sistema restaurará automáticamente la copia anterior. ¿Quieres continuar?', { title: 'Reemplazar certificado HTTPS', confirmLabel: 'Reemplazar certificado', tone: 'warning' })
    if (!accepted) return

    setSaving(true)
    try {
      const response = await fetch('/api/settings/ssl', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
        body: JSON.stringify({ certificate_pem: certificatePem, private_key_pem: privateKeyPem }),
      })
      const payload = await readJson(response)
      if (!response.ok) throw new Error(errorText(payload, 'No se pudo aplicar el certificado. El activo se mantiene si falla la validación.'))
      if (payload.certificate) setStatus({ https_enabled: true, https_port: payload.https_port ?? status?.https_port ?? 443, certificate: payload.certificate })
      setCertificatePem('')
      setPrivateKeyPem('')
      setShowPrivateKey(false)
      if (certificateFile.current) certificateFile.current.value = ''
      if (privateKeyFile.current) privateKeyFile.current.value = ''
      setNotice('Certificado actualizado y servicio web recargado. Copia de seguridad: ' + (payload.backup_id ?? 'guardada') + '.')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo aplicar el certificado.')
      await refresh()
    } finally {
      setSaving(false)
    }
  }

  async function finishInitialSetup() {
    setError('')
    setNotice('')
    setSaving(true)
    try {
      const response = await fetch('/api/auth/setup/complete', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-CSRF-Token': csrfToken },
      })
      const payload = await readJson(response)
      if (!response.ok) throw new Error(errorText(payload, 'No se pudo completar la configuración inicial.'))
      onSetupComplete?.()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo completar la configuración inicial.')
    } finally {
      setSaving(false)
    }
  }

  const cert = status?.certificate
  const fingerprint = cert?.fingerprint_sha256 ? cert.fingerprint_sha256.match(/.{1,2}/g)?.join(':') ?? cert.fingerprint_sha256 : '—'

  return (
    <section className="page-content portal-settings-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />PROTECCIÓN DEL PORTAL</div>
          <h1>Configuración</h1>
          <p>Administra el certificado HTTPS con el que se protege este panel.</p>
        </div>
        <span className="portal-tls-pill"><i aria-hidden="true" />HTTPS ACTIVO</span>
      </div>

      <div className="portal-settings-layout">
        <article className="panel portal-tls-card">
          <div className="panel-heading">
            <div><span className="panel-kicker">CERTIFICADO ACTUAL</span><h2>Conexión segura del panel</h2></div>
            <button type="button" className="portal-tls-secondary" onClick={() => void refresh()} disabled={loading}>{loading ? 'Consultando…' : 'Actualizar datos'}</button>
          </div>
          {error && !cert && <div className="portal-tls-message is-error" role="alert">{error}</div>}
          {cert ? <>
            <div className="portal-tls-banner" role="status"><i aria-hidden="true" /><div><strong>HTTPS está activo</strong><span>Este certificado se presenta en las conexiones al portal.</span></div></div>
            <dl className="portal-tls-details">
              <div><dt>Puerto HTTPS</dt><dd>{status?.https_port ?? 443}</dd></div>
              <div><dt>Emitido para</dt><dd>{cert.subject || '—'}</dd></div>
              <div><dt>Entidad emisora</dt><dd>{cert.issuer || '—'}</dd></div>
              <div><dt>Válido desde</dt><dd>{formatDate(cert.not_before)}</dd></div>
              <div><dt>Válido hasta</dt><dd>{formatDate(cert.not_after)}</dd></div>
              <div className="portal-tls-fingerprint"><dt>Huella SHA-256</dt><dd>{fingerprint}</dd></div>
            </dl>
          </> : !error ? <div className="portal-tls-loading">{loading ? 'Consultando el certificado activo…' : 'No hay información del certificado.'}</div> : null}
          <div className="portal-tls-info"><i aria-hidden="true" /><p>El certificado nuevo debe estar en formato PEM y corresponder a la clave privada. Se valida antes de activarlo. Si Nginx no supera la comprobación o la recarga, se restaura automáticamente el certificado anterior.</p></div>
        </article>

        <article className="panel portal-tls-form-card">
          <div className="panel-heading">
            <div><span className="panel-kicker">CAMBIAR CERTIFICADO</span><h2>Instalar certificado HTTPS</h2></div>
            <span className="portal-tls-tag">Solo administradores</span>
          </div>
          <p className="portal-tls-intro">Carga los archivos PEM o pega su contenido. La clave se oculta al escribir y no se conserva después de aplicarla.</p>
          <form onSubmit={applyCertificate}>
            <label className="portal-tls-field">
              <span>Certificado y cadena completa</span>
              <span className="portal-tls-file-row"><input ref={certificateFile} type="file" accept=".pem,.crt,.cer,application/x-pem-file" onChange={(event) => void loadFile(event, setCertificatePem)} /></span>
              <textarea value={certificatePem} onChange={(event) => setCertificatePem(event.target.value)} rows={8} spellCheck={false} autoComplete="off" placeholder="-----BEGIN CERTIFICATE-----" aria-label="Certificado y cadena completa en formato PEM" />
            </label>
            <label className="portal-tls-field">
              <span className="portal-tls-key-heading">Clave privada PEM<button type="button" className="portal-tls-reveal" onClick={() => setShowPrivateKey((value) => !value)} aria-pressed={showPrivateKey}>{showPrivateKey ? 'Ocultar clave' : 'Mostrar clave'}</button></span>
              <span className="portal-tls-file-row"><input ref={privateKeyFile} type="file" accept=".pem,.key,application/x-pem-file" onChange={(event) => void loadFile(event, setPrivateKeyPem)} /></span>
              <textarea className={showPrivateKey ? '' : 'portal-tls-key-masked'} value={privateKeyPem} onChange={(event) => setPrivateKeyPem(event.target.value)} rows={8} spellCheck={false} autoComplete="off" placeholder="-----BEGIN PRIVATE KEY-----" aria-label="Clave privada PEM" />
              <small>Debe ser una clave sin cifrado de contraseña.</small>
            </label>
            {error && <div className="portal-tls-message is-error" role="alert">{error}</div>}
            {notice && <div className="portal-tls-message is-success" role="status">{notice}</div>}
            <div className="portal-tls-actions"><button type="submit" className="portal-tls-submit" disabled={saving || !certificatePem.trim() || !privateKeyPem.trim()}>{saving ? 'Validando y aplicando…' : 'Aplicar certificado'}</button><span>Solo se envían al servidor al pulsar «Aplicar certificado».</span></div>
          </form>
        </article>
      </div>
      {setupMode && (
        <div className="portal-tls-setup-next">
          <div><strong>Acceso web por HTTPS</strong>
            <p>El puerto {status?.https_port ?? 'configurado durante la instalación'} ya está en servicio. Puedes cargar aquí el certificado definitivo o mantener el actual y cambiarlo más adelante desde Configuración.</p>
          </div>
          <button type="button" className="portal-tls-submit" disabled={saving} onClick={() => void finishInitialSetup()}>{saving ? 'Terminando…' : 'Entrar al panel'}</button>
        </div>
      )}
    </section>
  )
}
