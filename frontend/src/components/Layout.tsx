import { NavLink, Outlet } from 'react-router-dom';

import { cx } from '../lib/cx';

const NAV = [
  { to: '/', label: 'Library', end: true },
  { to: '/upload', label: 'Upload' },
  { to: '/jobs', label: 'Jobs' },
];

export function Layout() {
  return (
    <div className="min-h-screen bg-[radial-gradient(ellipse_at_top,_rgba(45,212,191,0.08),_transparent_60%)]">
      <header className="sticky top-0 z-20 border-b border-ink-800 bg-ink-950/80 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4 sm:px-6">
          <NavLink to="/" className="flex items-center gap-2.5 font-semibold tracking-tight">
            <img src="/favicon.svg" alt="" className="h-7 w-7" />
            <span>
              Stream<span className="text-brand-400">Forge</span>
            </span>
          </NavLink>
          <nav className="flex items-center gap-1" aria-label="Main">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }) =>
                  cx(
                    'rounded-lg px-3 py-1.5 text-sm transition',
                    isActive ? 'bg-ink-800 text-ink-100' : 'text-ink-400 hover:text-ink-100',
                  )
                }
              >
                {n.label}
              </NavLink>
            ))}
            <a
              href="/docs"
              className="ml-2 hidden rounded-lg px-3 py-1.5 text-sm text-ink-400 hover:text-ink-100 sm:block"
            >
              API
            </a>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}
