import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

const icons = {
  error: AlertCircle,
  success: CheckCircle2,
  info: Info,
};

export default function FeedbackBanner({
  type = "info",
  message,
  actionLabel,
  onAction,
  onDismiss,
}) {
  const Icon = icons[type] ?? Info;

  return (
    <div className={`feedback-banner feedback-${type}`} role={type === "error" ? "alert" : "status"}>
      <Icon size={18} aria-hidden="true" />
      <p>{message}</p>
      {actionLabel && onAction ? (
        <button className="feedback-action" type="button" onClick={onAction}>
          {actionLabel}
        </button>
      ) : null}
      {onDismiss ? (
        <button
          className="feedback-dismiss"
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss message"
        >
          <X size={16} />
        </button>
      ) : null}
    </div>
  );
}
