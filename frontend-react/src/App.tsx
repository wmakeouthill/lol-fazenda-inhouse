// App Component
// Migrated from Angular App component (app.ts)

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuthStore } from '@/stores/auth.store';
import { useElectron } from '@/shared/hooks/useElectron';
import { useApp } from './App.hooks';
import * as S from './App.styles';
import { getProfileIconUrl } from '@/shared/utils/formatters';
import { DashboardPage } from '@/features/dashboard/pages';
import { QueuePage } from '@/features/queue/pages';
import { MatchHistoryPage } from '@/features/match-history/pages';
import { MatchFound } from '@/features/match/components';
import { SettingsPage as Settings } from '@/features/settings';
// Import global styles
import '@/shared/styles/global.css';
import '@/shared/styles/animations.css';

// Create React Query client
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5 * 60 * 1000, // 5 minutes
      gcTime: 10 * 60 * 1000, // 10 minutes
      retry: 2,
      refetchOnWindowFocus: false,
    },
  },
});

// Navigation items
const NAV_ITEMS = [
  { id: 'dashboard', label: '🎮 DASHBOARD' },
  { id: 'queue', label: '⚔️ FILA' },
  { id: 'history', label: '📜 HISTÓRICO' },
  { id: 'leaderboard', label: '🏆 RANKING' },
  { id: 'settings', label: '⚙️ AJUSTES' },
] as const;

function AppContent() {
  const { currentView, isConnected, isInQueue, setView, modals, status } = useApp();
  const currentPlayer = useAuthStore((s) => s.currentPlayer);
  const { isElectron } = useElectron();

  return (
    <S.AppContainer>
      {/* Header */}
      <S.AppHeader>
        <S.LogoSection>
          <S.Title>⚔️ LOL INHOUSE</S.Title>
          <S.Version>v1.0.0</S.Version>
        </S.LogoSection>

        <S.UserSection>
          {currentPlayer && (
            <S.PlayerInfo>
              <S.ProfileIcon
                src={getProfileIconUrl(currentPlayer.profileIconId ?? 29)}
                alt="Profile Icon"
                onError={(e) => {
                  (e.target as HTMLImageElement).src = getProfileIconUrl(29);
                }}
              />
              <S.PlayerDetails>
                <span className="summoner-name">
                  {currentPlayer.displayName || currentPlayer.summonerName}
                </span>
                <span className="mmr">{currentPlayer.currentMMR} MMR</span>
                {currentPlayer.rank && (
                  <span className="rank">{currentPlayer.rank.display}</span>
                )}
              </S.PlayerDetails>
            </S.PlayerInfo>
          )}

          <S.StatusIndicators>
            <S.Status $connected={status.backend}>
              {status.backend ? '🖥️ BACKEND' : '🖥️ BACKEND'}
            </S.Status>
            <S.Status $connected={status.discord}>
              {status.discord ? '💬 DISCORD' : '💬 DISCORD'}
            </S.Status>
            <S.Status $connected={status.lcu}>
              {status.lcu ? '🛡️ LCU' : '🛡️ LCU'}
            </S.Status>

            {isInQueue && (
              <S.Status $connected>
                ⏳ NA FILA
              </S.Status>
            )}
          </S.StatusIndicators>
        </S.UserSection>
      </S.AppHeader>

      {/* Navigation */}
      <S.NavButtons>
        {NAV_ITEMS.map((item) => (
          <S.NavButton
            key={item.id}
            $active={currentView === item.id}
            onClick={() => setView(item.id as typeof currentView)}
          >
            {item.label}
          </S.NavButton>
        ))}
      </S.NavButtons>

      {/* Content */}
      <S.Content>
        <S.ViewContainer>
          {currentView === 'dashboard' && (
            <DashboardPage onNavigate={setView} />
          )}

          {currentView === 'queue' && (
            <QueuePage />
          )}

          {currentView === 'history' && (
            <MatchHistoryPage />
          )}

          {currentView === 'leaderboard' && (
            <div>
              <h2>🏆 Ranking</h2>
              <p style={{ color: 'var(--text-secondary)' }}>
                Ranking de jogadores em desenvolvimento...
              </p>
              {/* TODO: Implementar LeaderboardPage */}
            </div>
          )}

          {currentView === 'settings' && (
            <Settings />
          )}
        </S.ViewContainer>
      </S.Content>

      {/* Modals */}
      <MatchFound />

      {modals.draft && (
        <div style={{
          position: 'fixed',
          inset: 0,
          background: 'rgba(0,0,0,0.8)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 1000,
        }}>
          <div style={{
            background: 'var(--bg-card)',
            padding: '2rem',
            borderRadius: '12px',
            border: '2px solid var(--cyber-blue)',
          }}>
            <h2 style={{ color: 'var(--cyber-blue)' }}>⚔️ Draft</h2>
            <p style={{ color: 'var(--text-secondary)' }}>Draft modal em desenvolvimento...</p>
          </div>
        </div>
      )}

      {/* TODO: Implementar GlobalNotifications component */}
    </S.AppContainer>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AppContent />
    </QueryClientProvider>
  );
}
