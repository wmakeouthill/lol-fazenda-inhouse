// Dashboard Component Styles
// Migrated from Angular dashboard.scss - Cyberpunk/LoL Theme

import styled, { css, keyframes } from 'styled-components';

// ============================================================================
// ANIMATIONS
// ============================================================================

const spin = keyframes`
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
`;

const pulse = keyframes`
  0%, 100% { opacity: 1; }
  50% { opacity: 0.6; }
`;

// ============================================================================
// DASHBOARD CONTAINER
// ============================================================================

export const Dashboard = styled.div`
  display: flex;
  flex-direction: column;
  gap: var(--spacing-lg);
  min-height: 100%;
  padding: var(--spacing-md);
`;

export const SectionTitle = styled.h2`
  font-size: 18px;
  font-weight: 600;
  margin-bottom: var(--spacing-lg);
  color: var(--primary-gold);
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
`;

// ============================================================================
// HERO SECTION
// ============================================================================

export const HeroSection = styled.div`
  background: var(--gradient-card);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-lg);
  padding: var(--spacing-xl);
  margin-bottom: var(--spacing-lg);
  backdrop-filter: blur(10px);
`;

export const HeroContent = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-xl);
`;

export const PlayerAvatar = styled.div`
  flex-shrink: 0;
  position: relative;
`;

export const ProfileIcon = styled.img`
  width: 180px;
  height: 180px;
  border-radius: 50%;
  border: 4px solid var(--primary-gold);
  box-shadow: 0 8px 25px rgba(200, 155, 60, 0.4);
  object-fit: cover;
  background: var(--bg-tertiary);
  transition: transform 0.3s ease;

  &:hover {
    transform: scale(1.05);
  }
`;

interface RankBadgeProps {
    $color?: string;
}

export const RankBadge = styled.div<RankBadgeProps>`
  position: absolute;
  bottom: 5px;
  right: 5px;
  background: ${({ $color }) => $color || 'var(--primary-gold)'};
  color: var(--bg-primary);
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
`;

export const PlayerInfoSection = styled.div`
  flex: 1;

  h1 {
    font-size: 28px;
    font-weight: 700;
    color: var(--text-primary);
    margin: 0 0 var(--spacing-sm) 0;
  }
`;

export const Subtitle = styled.p`
  font-size: 16px;
  color: var(--text-secondary);
  margin: 0 0 var(--spacing-lg) 0;
`;

export const Highlight = styled.span`
  color: var(--primary-gold);
  font-weight: 700;
`;

export const PlayerStatsRow = styled.div`
  display: flex;
  gap: var(--spacing-md);
  flex-wrap: wrap;
  margin-top: var(--spacing-lg);
`;

interface StatPillProps {
    $variant?: 'custom' | 'default';
}

export const StatPill = styled.div<StatPillProps>`
  background: var(--bg-tertiary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-sm) var(--spacing-md);
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
  transition: all 0.3s ease;

  &:hover {
    border-color: var(--primary-gold);
    background: rgba(200, 155, 60, 0.1);
  }

  ${({ $variant }) => $variant === 'custom' && css`
    border-color: #8b5cf6;
    background: rgba(139, 92, 246, 0.1);

    &:hover {
      border-color: #8b5cf6;
      background: rgba(139, 92, 246, 0.2);
    }
  `}
`;

export const StatIcon = styled.span`
  font-size: 16px;
`;

export const StatValue = styled.span<{ $loading?: boolean }>`
  font-weight: 700;
  color: var(--text-primary);

  ${({ $loading }) => $loading && css`
    opacity: 0.6;
    animation: ${pulse} 1.5s infinite;
  `}
`;

export const StatLabel = styled.span`
  font-size: 12px;
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.5px;
`;

// ============================================================================
// WELCOME NO PLAYER
// ============================================================================

export const WelcomeNoPlayer = styled.div`
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 300px;
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-lg);
  text-align: center;
`;

export const WelcomeContent = styled.div`
  h1 {
    font-size: 32px;
    margin-bottom: var(--spacing-md);
    color: var(--primary-gold);
  }

  p {
    font-size: 16px;
    color: var(--text-secondary);
    margin-bottom: var(--spacing-lg);
  }
`;

// ============================================================================
// QUICK ACTIONS SECTION
// ============================================================================

export const QuickActionsSection = styled.section``;

export const ActionCards = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  gap: var(--spacing-lg);
`;

interface ActionCardProps {
    $variant?: 'primary' | 'secondary' | 'tertiary';
}

export const ActionCard = styled.button<ActionCardProps>`
  background: var(--bg-secondary);
  border: 2px solid var(--border-primary);
  border-radius: var(--radius-lg);
  padding: var(--spacing-xl);
  text-align: center;
  cursor: pointer;
  transition: all 0.3s ease;
  position: relative;
  overflow: hidden;
  color: var(--text-primary);

  &::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 4px;
    background: var(--gradient-primary);
    transform: scaleX(0);
    transition: transform 0.3s ease;
  }

  &:hover {
    transform: translateY(-4px);
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.3);

    &::before {
      transform: scaleX(1);
    }
  }

  ${({ $variant }) => $variant === 'primary' && css`
    border-color: var(--primary-blue);

    &:hover {
      border-color: var(--primary-gold);
      background: rgba(5, 150, 170, 0.1);
    }
  `}

  ${({ $variant }) => $variant === 'secondary' && css`
    border-color: var(--primary-gold);

    &:hover {
      border-color: var(--primary-blue);
      background: rgba(200, 155, 60, 0.1);
    }
  `}

  ${({ $variant }) => $variant === 'tertiary' && css`
    border-color: var(--text-secondary);

    &:hover {
      border-color: var(--primary-gold);
      background: rgba(138, 138, 138, 0.1);
    }
  `}
`;

export const ActionIcon = styled.div`
  font-size: 2.5rem;
  margin-bottom: var(--spacing-md);
`;

export const ActionTitle = styled.h3`
  margin: 0 0 var(--spacing-sm) 0;
  color: var(--text-primary);
  font-size: 18px;
`;

export const ActionDescription = styled.p`
  color: var(--text-secondary);
  margin: 0 0 var(--spacing-md) 0;
  font-size: 14px;
`;

export const ActionBadge = styled.div`
  background: var(--primary-gold);
  color: var(--bg-primary);
  padding: var(--spacing-xs) var(--spacing-sm);
  border-radius: var(--radius-sm);
  font-size: 12px;
  font-weight: 700;
  display: inline-block;
  margin-top: var(--spacing-sm);
`;

// ============================================================================
// QUEUE STATUS SECTION
// ============================================================================

export const QueueStatusSection = styled.section``;

export const StatusGrid = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--spacing-md);
`;

interface StatusCardProps {
    $active?: boolean;
}

export const StatusCard = styled.div<StatusCardProps>`
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-lg);
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
  transition: all 0.3s ease;

  &:hover {
    border-color: var(--primary-blue);
    transform: translateY(-2px);
  }

  ${({ $active }) => $active && css`
    border-color: var(--success);
    background: rgba(0, 255, 136, 0.05);
  `}
`;

export const StatusIcon = styled.div`
  width: 48px;
  height: 48px;
  border-radius: 50%;
  background: var(--bg-tertiary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
`;

export const StatusInfo = styled.div`
  flex: 1;
`;

export const StatusValue = styled.span`
  display: block;
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
  margin-bottom: var(--spacing-xs);
`;

export const StatusLabel = styled.span`
  font-size: 14px;
  color: var(--text-secondary);
`;

export const StatusTrend = styled.div`
  font-size: 20px;
`;

// ============================================================================
// RECENT ACTIVITY SECTION
// ============================================================================

export const RecentActivitySection = styled.section``;

export const LoadingMatches = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: var(--spacing-xl);
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-lg);
  margin-bottom: var(--spacing-lg);
`;

export const LoadingSpinner = styled.div`
  font-size: 2rem;
  margin-bottom: var(--spacing-md);
  animation: ${spin} 2s linear infinite;
`;

export const MatchesError = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: var(--spacing-xl);
  background: var(--bg-secondary);
  border: 1px solid var(--error);
  border-radius: var(--radius-lg);
  margin-bottom: var(--spacing-lg);
`;

export const ErrorIcon = styled.div`
  font-size: 2rem;
  margin-bottom: var(--spacing-md);
  color: var(--error);
`;

export const NoMatches = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: var(--spacing-xl);
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-lg);
  margin-bottom: var(--spacing-lg);
`;

export const NoMatchesIcon = styled.div`
  font-size: 3rem;
  margin-bottom: var(--spacing-md);
  opacity: 0.7;
`;

export const NoMatchesSubtitle = styled.p`
  color: var(--text-secondary);
  font-size: 14px;
  margin: 0;
`;

export const RecentMatches = styled.div`
  display: flex;
  flex-direction: column;
  gap: var(--spacing-md);
`;

interface MatchItemProps {
    $victory?: boolean;
}

export const MatchItem = styled.div<MatchItemProps>`
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-md);
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
  transition: all 0.3s ease;

  &:hover {
    border-color: var(--primary-gold);
    transform: translateX(4px);
  }

  ${({ $victory }) => $victory ? css`
    border-left: 4px solid var(--success);
  ` : css`
    border-left: 4px solid var(--error);
  `}
`;

export const MatchResult = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 80px;
`;

export const ResultIcon = styled.span`
  font-size: 20px;
  margin-bottom: var(--spacing-xs);
`;

interface ResultTextProps {
    $victory?: boolean;
}

export const ResultText = styled.span<ResultTextProps>`
  font-size: 12px;
  font-weight: 600;
  color: ${({ $victory }) => $victory ? 'var(--success)' : 'var(--error)'};
`;

export const MatchDetails = styled.div`
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: var(--spacing-xs);
`;

export const MatchInfo = styled.div`
  display: flex;
  flex-direction: column;
  gap: var(--spacing-xs);
`;

export const MatchMode = styled.span`
  font-weight: 600;
  color: var(--text-primary);
  font-size: 16px;
`;

export const MatchDuration = styled.span`
  font-size: 14px;
  color: var(--text-secondary);
`;

export const MatchChampion = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  margin-top: var(--spacing-xs);
`;

export const ChampionName = styled.span`
  background: var(--bg-tertiary);
  padding: var(--spacing-xs) var(--spacing-sm);
  border-radius: var(--radius-sm);
  font-size: 14px;
  font-weight: 600;
  color: var(--primary-gold);
  border: 1px solid var(--border-primary);
`;

export const KDA = styled.span`
  font-family: 'Courier New', monospace;
  font-size: 14px;
  color: var(--text-secondary);
  padding: var(--spacing-xs) var(--spacing-sm);
  background: var(--bg-tertiary);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-primary);
`;

export const MatchMMR = styled.div`
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  min-width: 60px;
`;

interface MMRChangeProps {
    $positive?: boolean;
}

export const MMRChange = styled.span<MMRChangeProps>`
  font-weight: 600;
  font-size: 16px;
  color: ${({ $positive }) => $positive ? 'var(--success)' : 'var(--error)'};
`;

export const MMRLabel = styled.span`
  font-size: 12px;
  color: var(--text-secondary);
`;

export const MatchDate = styled.div`
  min-width: 100px;
  text-align: right;
  font-size: 14px;
  color: var(--text-secondary);
`;

export const ViewAllMatches = styled.div`
  text-align: center;
  margin-top: var(--spacing-md);
`;

// ============================================================================
// PERFORMANCE SECTION
// ============================================================================

export const PerformanceSection = styled.section``;

export const PerformanceGrid = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--spacing-md);
`;

export const PerformanceCard = styled.div`
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-lg);
  text-align: center;
  transition: all 0.3s ease;

  &:hover {
    border-color: var(--primary-gold);
    transform: translateY(-2px);
    box-shadow: 0 8px 20px rgba(0, 0, 0, 0.2);
  }
`;

export const PerfHeader = styled.div`
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--spacing-sm);
  margin-bottom: var(--spacing-md);
`;

export const PerfIcon = styled.span`
  font-size: 18px;
`;

export const PerfTitle = styled.span`
  font-size: 14px;
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.5px;
`;

export const PerfValue = styled.div`
  font-size: 24px;
  font-weight: 700;
  color: var(--text-primary);
  margin-bottom: var(--spacing-xs);
`;

export const PerfSubtitle = styled.div`
  font-size: 12px;
  color: var(--text-secondary);
`;

// ============================================================================
// TIPS SECTION
// ============================================================================

export const TipsSection = styled.section``;

export const TipCard = styled.div`
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-lg);
  padding: var(--spacing-xl);
  display: flex;
  align-items: flex-start;
  gap: var(--spacing-lg);
`;

export const TipIcon = styled.div`
  font-size: 2rem;
  flex-shrink: 0;
`;

export const TipContent = styled.div`
  flex: 1;

  h3 {
    margin: 0 0 var(--spacing-sm) 0;
    color: var(--primary-gold);
    font-size: 18px;
  }

  p {
    margin: 0;
    color: var(--text-secondary);
    font-size: 16px;
    line-height: 1.6;
  }
`;

// ============================================================================
// BUTTON
// ============================================================================

export const Button = styled.button<{ $variant?: 'primary' | 'secondary' }>`
  padding: var(--spacing-md) var(--spacing-xl);
  font-size: 16px;
  border-radius: var(--radius-md);
  font-weight: 600;
  transition: all 0.3s ease;
  cursor: pointer;
  border: 2px solid transparent;

  ${({ $variant }) => $variant === 'primary' ? css`
    background: var(--gradient-primary);
    color: white;
    border-color: var(--primary-gold);

    &:hover {
      transform: translateY(-2px);
      box-shadow: 0 8px 25px rgba(200, 155, 60, 0.3);
    }
  ` : css`
    background: var(--bg-tertiary);
    color: var(--text-primary);
    border-color: var(--border-primary);

    &:hover {
      border-color: var(--primary-gold);
      background: rgba(200, 155, 60, 0.1);
    }
  `}
`;
