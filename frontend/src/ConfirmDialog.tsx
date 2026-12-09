import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

type ConfirmOptions = {
  title?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'default' | 'warning' | 'danger';
};

type Confirmation = {
  message: string;
  options: ConfirmOptions;
};

type ConfirmAction = (message: string, options?: ConfirmOptions) => Promise<boolean>;
const ConfirmContext = createContext<ConfirmAction | null>(null);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [request, setRequest] = useState<Confirmation | null>(null);
  const resolveRef = useRef<((accepted: boolean) => void) | null>(null);
  const cancelButtonRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLElement>(null);

  const finish = useCallback((accepted: boolean) => {
    const resolve = resolveRef.current;
    resolveRef.current = null;
    setRequest(null);
    resolve?.(accepted);
  }, []);

  const confirm = useCallback<ConfirmAction>((message, options = {}) => new Promise((resolve) => {
    if (resolveRef.current) {
      resolve(false);
      return;
    }
    resolveRef.current = resolve;
    setRequest({ message, options });
  }), []);

  useEffect(() => {
    if (!request) return;
    cancelButtonRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        finish(false);
        return;
      }
      if (event.key !== 'Tab') return;
      const buttons = dialogRef.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)');
      if (!buttons?.length) return;
      const first = buttons[0];
      const last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [request, finish]);

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {request && (
        <div
          className="confirm-dialog-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) finish(false);
          }}
        >
          <section
            className={`confirm-dialog is-${request.options.tone ?? 'default'}`}
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="confirm-dialog-title"
            aria-describedby="confirm-dialog-message"
            ref={dialogRef}
          >
            <span className="confirm-dialog-kicker">CONFIRMACIÓN</span>
            <h2 id="confirm-dialog-title">{request.options.title ?? 'Confirmar acción'}</h2>
            <p id="confirm-dialog-message">{request.message}</p>
            <div className="confirm-dialog-actions">
              <button
                type="button"
                className="confirm-dialog-cancel"
                ref={cancelButtonRef}
                onClick={() => finish(false)}
              >
                {request.options.cancelLabel ?? 'Cancelar'}
              </button>
              <button
                type="button"
                className="confirm-dialog-confirm"
                onClick={() => finish(true)}
              >
                {request.options.confirmLabel ?? 'Continuar'}
              </button>
            </div>
          </section>
        </div>
      )}
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error('useConfirm debe usarse dentro de ConfirmProvider.');
  return confirm;
}
