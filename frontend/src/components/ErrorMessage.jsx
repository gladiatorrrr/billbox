// ErrorMessage.jsx — a red box with a readable error. Shows nothing if there's no error.
// onRetry (optional) adds a "Try again" button.
export default function ErrorMessage({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="error" role="alert">
      <span>{error}</span>
      {onRetry && (
        <button className="btn btn-small" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}
