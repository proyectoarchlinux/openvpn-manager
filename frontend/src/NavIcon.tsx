type IconName = 'overview' | 'server' | 'clients' | 'network' | 'settings' | 'audit' | 'users' | 'shield';

const paths: Record<IconName, React.ReactNode> = {
  overview: <><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></>,
  server: <><rect x="3" y="3.5" width="18" height="7" rx="1.8"/><rect x="3" y="13.5" width="18" height="7" rx="1.8"/><path d="M7 7h.1M7 17h.1M11 7h6M11 17h6"/></>,
  clients: <><rect x="2.5" y="4" width="14" height="11" rx="2"/><path d="M5 19h8m-4-4v4"/><rect x="17" y="10" width="5" height="11" rx="1.3"/></>,
  network: <><rect x="9" y="2.5" width="6" height="5.5" rx="1.3"/><rect x="2" y="16" width="6" height="5.5" rx="1.3"/><rect x="16" y="16" width="6" height="5.5" rx="1.3"/><path d="M12 8v4.5M5 16v-3.5h14V16"/></>,
  settings: <><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2" fill="#101820"/><circle cx="16" cy="12" r="2" fill="#101820"/><circle cx="10" cy="18" r="2" fill="#101820"/></>,
  audit: <><rect x="5" y="4" width="14" height="18" rx="2"/><rect x="9" y="2" width="6" height="4" rx="1"/><path d="M9 10h6m-6 4h6m-6 4h4"/></>,
  users: <><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20v-1.5a6.5 6.5 0 0 1 13 0V20M16 5a3.5 3.5 0 0 1 0 7m2 3a5 5 0 0 1 3.5 4.5V20"/></>,
  shield: <><path d="M12 2.5 20 6v5.5c0 5-3.3 8-8 10-4.7-2-8-5-8-10V6l8-3.5Z"/><rect x="9" y="10.5" width="6" height="5.5" rx="1"/><path d="M10 10.5V9a2 2 0 0 1 4 0v1.5"/></>,
};

export default function NavIcon({ name }: { name: IconName }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}
