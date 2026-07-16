import { createRoot } from 'react-dom/client';

import App from './App';

import './index.css';

// The generated API client already uses /api/* paths (matching the Replit
// path-based proxy that routes /api → API server). No setBaseUrl needed.

createRoot(document.getElementById('root')!).render(<App />);
