// Loading.jsx — shown while data is being fetched.
export default function Loading({ text = "Loading…" }) {
  return (
    <p className="loading" role="status">
      <span className="spinner" aria-hidden="true" /> {text}
    </p>
  );
}
