type Props = { className?: string };

export default function ProjectSignature({ className = '' }: Props) {
  const classes = ['project-signature', className].filter(Boolean).join(' ');
  return (
    <div className={classes} aria-label="proyectoarchlinux - Daniel Nogales Iglesias">
      <a href="https://github.com/proyectoarchlinux" target="_blank" rel="noopener noreferrer">proyectoarchlinux</a>
      <span className="project-signature-separator" aria-hidden="true">-</span>
      <span>Daniel Nogales Iglesias</span>
    </div>
  );
}
