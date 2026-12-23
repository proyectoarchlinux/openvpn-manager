import { useLayoutEffect, useRef, useState } from 'react';
import './ConfirmDialog.css';

type Request = { message: string; resolve: (accepted: boolean) => void };
let pending = false;

export function confirmAction(message: string): Promise<boolean> {
  if (pending) return Promise.resolve(false);
  pending = true;
  return new Promise((resolve) => {
    window.dispatchEvent(new CustomEvent<Request>('portal-confirm', { detail: {
      message, resolve: (accepted) => { pending = false; resolve(accepted); },
    } }));
  });
}

export function ConfirmDialog() {
  const [request, setRequest] = useState<Request | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const receive = (event: Event) => setRequest((event as CustomEvent<Request>).detail);
    window.addEventListener('portal-confirm', receive);
    return () => window.removeEventListener('portal-confirm', receive);
  }, []);
  useLayoutEffect(() => {
    if (request && dialog.current && !dialog.current.open) {
      dialog.current.showModal();
      cancel.current?.focus();
    }
  }, [request]);
  function finish(accepted: boolean) {
    dialog.current?.close();
    request?.resolve(accepted);
    setRequest(null);
  }
  const destructive = /revocar|eliminar|desactivar|cortará|recreará/i.test(request?.message || '');
  return <dialog ref={dialog} className="portal-confirm" aria-labelledby="confirm-title" aria-describedby="confirm-message"
    onCancel={(event) => { event.preventDefault(); finish(false); }}>
    <div className="confirm-kicker"><span /> OPENVPN MANAGER</div>
    <h2 id="confirm-title">{destructive ? 'Confirmar cambio' : 'Confirmar acción'}</h2>
    <p id="confirm-message">{request?.message}</p>
    <div className="confirm-actions">
      <button ref={cancel} type="button" className="confirm-cancel" onClick={() => finish(false)}>Cancelar</button>
      <button type="button" className={destructive ? 'confirm-accept danger' : 'confirm-accept'} onClick={() => finish(true)}>Confirmar</button>
    </div>
  </dialog>;
}
