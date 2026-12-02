import { lazy, Suspense } from 'react';
import { Link, Route, Routes } from 'react-router-dom';

import { Layout } from './components/Layout';
import { EmptyState, Spinner } from './components/ui';
import { JobsPage } from './pages/JobsPage';
import { LibraryPage } from './pages/LibraryPage';
import { UploadPage } from './pages/UploadPage';

// The player page pulls in hls.js, dash.js and Recharts; load it on demand.
const WatchPage = lazy(() => import('./pages/WatchPage').then((m) => ({ default: m.WatchPage })));

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<LibraryPage />} />
        <Route path="upload" element={<UploadPage />} />
        <Route path="jobs" element={<JobsPage />} />
        <Route
          path="watch/:id"
          element={
            <Suspense fallback={<Spinner label="Loading player" />}>
              <WatchPage />
            </Suspense>
          }
        />
        <Route
          path="*"
          element={
            <EmptyState
              title="Page not found"
              action={
                <Link to="/" className="text-brand-400">
                  Back to library
                </Link>
              }
            />
          }
        />
      </Route>
    </Routes>
  );
}
