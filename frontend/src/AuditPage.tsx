import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';

const PAGE_SIZE = 25;
type AuditCategory = 'all' | 'clients' | 'server' | 'users';
type AuditEvent = {
  id: string;
  category: Exclude<AuditCategory, 'all'>;
  event_type: string;
  label: string;
  actor: string;
  target: string | null;
  created_at: string;
};
type AuditPageResult = { items: AuditEvent[]; total: number; offset: number; limit: number };

function formatDate(value: string) {
  return new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

const categoryLabel: Record<AuditEvent['category'], string> = {
  clients: 'Clientes',
  server: 'Servidor',
  users: 'Usuarios',
};

const actionLabels: Record<string, string> = {
  'client.registered': 'Alta de cliente',
  'client.deleted': 'Cliente eliminado',
  'client.profile_issued': 'Perfil emitido',
  'client.profile_revoked': 'Certificado revocado',
  'client.credentials_updated': 'Credenciales actualizadas',
  'server_config.saved': 'Configuración guardada',
  'server_config.activated': 'Política de perfiles activada',
  'user.bootstrap': 'Administrador configurado',
  'user.created': 'Usuario creado',
  'user.updated': 'Usuario actualizado',
  'user.deleted': 'Usuario eliminado',
  'login.succeeded': 'Inicio de sesión correcto',
  'login.failed': 'Inicio de sesión rechazado',
  logout: 'Cierre de sesión',
};

export default function AuditPage() {
  const [category, setCategory] = useState<AuditCategory>('all');
  const [eventType, setEventType] = useState('');
  const [actorInput, setActorInput] = useState('');
  const [actor, setActor] = useState('');
  const [expandedEvent, setExpandedEvent] = useState<string | null>(null);
  const [queryInput, setQueryInput] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);
  const [result, setResult] = useState<AuditPageResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      category,
      event_type: eventType,
      actor,
      search: query,
      offset: String(page * PAGE_SIZE),
      limit: String(PAGE_SIZE),
    });
    setLoading(true);
    setError('');
    fetch(`/api/audit-events?${params.toString()}`, {
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          let message = 'No se pudo cargar la auditoría.';
          try {
            const body = await response.json() as { detail?: string };
            if (body.detail) message = body.detail;
          } catch { /* Keep the friendly fallback. */ }
          throw new Error(message);
        }
        return response.json() as Promise<AuditPageResult>;
      })
      .then(setResult)
      .catch((reason: unknown) => {
        if (reason instanceof Error && reason.name === 'AbortError') return;
        setError(reason instanceof Error ? reason.message : 'No se pudo cargar la auditoría.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [category, eventType, actor, query, page]);

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPage(0);
    setQuery(queryInput.trim());
    setActor(actorInput.trim());
  }

  function clearSearch() {
    setCategory('all');
    setEventType('');
    setActorInput('');
    setActor('');
    setQueryInput('');
    setQuery('');
    setExpandedEvent(null);
    setPage(0);
  }

  const total = result?.total ?? 0;
  const firstItem = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const lastItem = Math.min((page + 1) * PAGE_SIZE, total);
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="page-content audit-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />TRAZABILIDAD</div>
          <h1>Auditoría</h1>
          <p>Consulta quién hizo cambios en clientes, configuración y cuentas del portal.</p>
        </div>
        <span className="environment-pill"><span />REGISTRO LOCAL</span>
      </section>

      <section className="panel audit-panel" aria-labelledby="audit-panel-title">
        <div className="panel-heading">
          <div><span className="panel-kicker">HISTORIAL DEL PORTAL</span><h2 id="audit-panel-title">Actividad registrada</h2></div>
          <span className="audit-total">{total} {total === 1 ? 'evento' : 'eventos'}</span>
        </div>
        <p className="audit-description">El historial muestra acciones registradas por el sistema. Las contraseñas y claves privadas no se muestran aquí.</p>

        <form className="audit-filters" onSubmit={submitSearch}>
          <label>
            Área
            <select value={category} onChange={(event) => { setCategory(event.target.value as AuditCategory); setPage(0); }}>
              <option value="all">Todas</option>
              <option value="clients">Clientes</option>
              <option value="server">Servidor</option>
              <option value="users">Usuarios</option>
            </select>
          </label>
          <label>
            Acción
            <select value={eventType} onChange={(event) => { setEventType(event.target.value); setPage(0); }}>
              <option value="">Todas las acciones</option>
              {Object.entries(actionLabels).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
          <label>
            Usuario
            <input value={actorInput} onChange={(event) => setActorInput(event.target.value)} maxLength={100} placeholder="admin" />
          </label>
          <label className="audit-search-field">
            Buscar
            <input value={queryInput} onChange={(event) => setQueryInput(event.target.value)} maxLength={100} placeholder="Persona, cliente o acción" />
          </label>
          <button className="audit-filter-button" type="submit">Filtrar</button>
          {(category !== 'all' || eventType || actor || actorInput || query || queryInput) && (
            <button className="audit-clear-button" type="button" onClick={clearSearch}>Limpiar filtros</button>
          )}
        </form>

        {error && <p className="audit-error" role="alert">{error}</p>}
        {loading && <p className="audit-state">Cargando actividad…</p>}
        {!loading && !error && result?.items.length === 0 && (
          <div className="audit-empty"><strong>No hay actividad para mostrar</strong><span>Prueba otro filtro o realiza una acción en el portal.</span></div>
        )}
        {!loading && !error && result && result.items.length > 0 && (
          <>
            <ul className="audit-event-list">
              {result.items.map((event) => (
                <li className="audit-event" key={event.id}>
              <div className="audit-event-row">
                <div className="audit-event-main">
                  <div className="audit-event-heading"><strong>{event.label}</strong><span className={'audit-category ' + event.category}>{categoryLabel[event.category]}</span></div>
                  {event.target && <span className="audit-event-target">{event.target}</span>}
                </div>
                <div className="audit-event-meta"><time dateTime={event.created_at}>{formatDate(event.created_at)}</time><span>Por {event.actor}</span></div>
                <button className="audit-detail-toggle" type="button" aria-expanded={expandedEvent === event.id} aria-controls={'audit-details-' + event.id} onClick={() => setExpandedEvent(expandedEvent === event.id ? null : event.id)}>{expandedEvent === event.id ? 'Ocultar detalles' : 'Ver detalles'}</button>
              </div>
              {expandedEvent === event.id && (
                <div className="audit-event-details" id={'audit-details-' + event.id}>
                  <dl>
                    <div><dt>Área</dt><dd>{categoryLabel[event.category]}</dd></div>
                    <div><dt>Acción</dt><dd>{actionLabels[event.event_type] ?? event.event_type}</dd></div>
                    <div><dt>Identificador</dt><dd><code>{event.id}</code></dd></div>
                    <div><dt>Usuario</dt><dd>{event.actor}</dd></div>
                    <div><dt>Objetivo</dt><dd>{event.target ?? '—'}</dd></div>
                    <div><dt>Fecha y hora</dt><dd>{new Intl.DateTimeFormat('es-ES', { dateStyle: 'full', timeStyle: 'long' }).format(new Date(event.created_at))}</dd></div>
                  </dl>
                </div>
              )}
            </li>
              ))}
            </ul>
            <div className="audit-pagination">
              <span>Mostrando {firstItem}–{lastItem} de {total}</span>
              <div>
                <button type="button" onClick={() => setPage((value) => Math.max(0, value - 1))} disabled={page === 0 || loading}>Anterior</button>
                <span>Página {page + 1} de {pageCount}</span>
                <button type="button" onClick={() => setPage((value) => value + 1)} disabled={lastItem >= total || loading}>Siguiente</button>
              </div>
            </div>
          </>
        )}
      </section>
      <footer className="page-footer"><span>OpenVPN Manager <b>v0.1.0</b></span><span><i />Registro local de administración</span></footer>
    </div>
  );
}
