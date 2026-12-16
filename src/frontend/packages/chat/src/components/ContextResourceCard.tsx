import { Outlined } from 'bisheng-icons';
import { forwardRef, type ReactNode } from 'react';
import '../styles/context-resource.css';

interface ContextResourceCardProps {
  icon: ReactNode;
  label: string;
  description?: string;
  title?: string;
  actionLabel?: string;
  removeLabel?: string;
  onRemove?: () => void;
  onClick?: () => void;
  thumbnail?: boolean;
  expanded?: boolean;
}

export const ContextResourceCard = forwardRef<HTMLDivElement, ContextResourceCardProps>(
  function ContextResourceCard({ icon, label, description, title, actionLabel, removeLabel = 'Remove',
    onRemove, onClick, thumbnail = false, expanded }, ref) {
    const tooltip = title ?? (thumbnail ? [label, description].filter(Boolean).join(' · ') : undefined);
    return <div ref={ref} className={['dsh-composer-chip group', thumbnail && 'dsh-composer-thumbnail', onClick && 'cursor-pointer'].filter(Boolean).join(' ')}
      data-composer-resource={onRemove ? '' : undefined} title={tooltip} aria-label={actionLabel} aria-expanded={expanded}
      role={onClick ? 'button' : undefined} tabIndex={onRemove || onClick ? 0 : undefined}
      onClick={event => { if (onRemove) event.currentTarget.focus(); onClick?.(); }}
      onKeyDown={event => {
        if (onClick && event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
          event.preventDefault();
          onClick();
        }
      }}>
      <span className="dsh-resource-icon">{icon}</span>
      <span className="dsh-resource-body" title={title ?? label}>
        <span className="dsh-resource-name">{label}</span>
        {description && <span className="dsh-resource-meta">{description}</span>}
      </span>
      {onRemove && <button type="button" className="dsh-resource-remove" data-composer-remove aria-label={removeLabel}
        onClick={event => { event.stopPropagation(); onRemove(); }}>
        <Outlined.Close size={12} />
      </button>}
    </div>;
  },
);
