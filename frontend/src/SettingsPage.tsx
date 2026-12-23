import InternalCaPage from './InternalCaPage';
import PortalSettingsPage from './PortalSettingsPage';
import MasterConnectivityPage from './MasterConnectivityPage';
import NavIcon from './NavIcon';
import './SettingsPage.css';

type SettingsSection = 'home' | 'https' | 'master' | 'internal-ca';

export default function SettingsPage({ csrfToken, section }: { csrfToken: string; section: SettingsSection }) {
  if (section !== 'home') {
    return <div className="page-content settings-detail">
      <a className="settings-back" href="#settings"><span aria-hidden="true">←</span> Volver a Configuración</a>
      <div className="settings-section">
        {section === 'internal-ca' ? <InternalCaPage csrfToken={csrfToken} /> : section === 'https' ? <PortalSettingsPage csrfToken={csrfToken} /> : <MasterConnectivityPage csrfToken={csrfToken} />}
      </div>
    </div>;
  }
  return <div className="page-content settings-hub">
    <section className="page-heading">
      <div>
        <div className="eyebrow"><span className="eyebrow-line" />CONFIGURACIÓN DEL PORTAL</div>
        <h1>Configuración</h1>
        <p>Selecciona una sección para administrar el portal.</p>
      </div>
    </section>
    <nav className="settings-sections" aria-label="Secciones de configuración">
      <a href="#settings/https">
        <span className="settings-section-icon"><NavIcon name="shield" /></span>
        <span className="settings-section-copy"><strong>HTTPS y certificados</strong><small>Protección y certificado del panel web</small></span>
        <span className="settings-section-arrow" aria-hidden="true">›</span>
      </a>
      <a href="#settings/internal-ca">
        <span className="settings-section-icon"><NavIcon name="shield" /></span>
        <span className="settings-section-copy"><strong>Certificados internos</strong><small>Crear una CA privada y emitir certificados HTTPS</small></span>
        <span className="settings-section-arrow" aria-hidden="true">›</span>
      </a>
      <a href="#settings/master">
        <span className="settings-section-icon"><NavIcon name="network" /></span>
        <span className="settings-section-copy"><strong>Conexión Master</strong><small>Emparejamiento y estado de la conexión</small></span>
        <span className="settings-section-arrow" aria-hidden="true">›</span>
      </a>
    </nav>
  </div>;
}
