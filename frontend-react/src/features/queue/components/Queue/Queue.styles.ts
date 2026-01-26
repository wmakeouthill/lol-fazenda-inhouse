// Queue Component Styles
// Migrated from Queue.scss

import styled, { css, keyframes } from 'styled-components';

// Animations
const fadeInUp = keyframes`
  from { opacity: 0; transform: translateY(20px); }
  to { opacity: 1; transform: translateY(0); }
`;

const pulse = keyframes`
  0% { transform: scale(0.95); opacity: 0.7; }
  50% { transform: scale(1.05); opacity: 1; }
  100% { transform: scale(0.95); opacity: 0.7; }
`;

// Common mixins
const cardStyle = css`
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-md);
`;

export const Container = styled.div`
  max-width: 1200px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--spacing-md);
  padding: var(--spacing-md);
  height: 100%;
`;

// Header Section
export const Header = styled.div`
  ${cardStyle}
  text-align: center;
  padding: var(--spacing-lg);
  border-radius: var(--radius-lg);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  animation: ${fadeInUp} 0.6s ease-out;

  h2 {
    font-size: 1.5rem; /* font-size-xl */
    margin-bottom: var(--spacing-xs);
    color: var(--primary-gold);
    font-weight: 700;
  }
`;

export const QueueStatus = styled.div<{ $color: string }>`
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--spacing-sm);
  font-size: 0.875rem; /* font-size-sm */
  font-weight: 600;
  margin-bottom: var(--spacing-xs);
  color: ${({ $color }) => $color};
`;

export const StatusIndicator = styled.span<{ $color: string }>`
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background-color: ${({ $color }) => $color};
  animation: ${pulse} 2s infinite;
`;

export const DiscordToggle = styled.div`
  margin-top: var(--spacing-sm);
  padding: var(--spacing-sm);
  background: var(--bg-tertiary);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-primary);
  display: inline-block;
  min-width: 250px;
`;

export const DiscordStatus = styled.div<{ $connected: boolean }>`
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--spacing-sm);
  font-size: 0.875rem;
  font-weight: 600;
  color: ${({ $connected }) => $connected ? 'var(--success)' : 'var(--text-secondary)'};
  margin-bottom: var(--spacing-xs);

  i {
    font-size: 1rem;
  }
`;

export const DiscordUser = styled.div`
  margin-top: var(--spacing-xs);
  font-size: 0.875rem;
  color: var(--text-secondary);
`;

// Player Info Section
export const PlayerInfoCard = styled.div`
  ${cardStyle}
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
  border-radius: var(--radius-md);
`;

export const PlayerAvatar = styled.div`
  position: relative;
`;

export const ProfileIcon = styled.img`
  width: 80px;
  height: 80px;
  border-radius: 50%;
  border: 3px solid var(--primary-gold);
  box-shadow: 0 4px 12px rgba(200, 155, 60, 0.3);
  object-fit: cover;
  background: var(--bg-tertiary);
  transition: transform 0.3s ease;

  &:hover {
    transform: scale(1.05);
  }
`;

export const PlayerLevel = styled.div`
  position: absolute;
  bottom: -5px;
  right: -5px;
  background: var(--primary-gold);
  color: var(--bg-primary);
  border-radius: 50%;
  width: 36px;
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.85rem;
  font-weight: bold;
  border: 2px solid var(--bg-secondary);
`;

export const PlayerDetails = styled.div`
  flex: 1;

  h3 {
    margin: 0 0 var(--spacing-sm) 0;
    color: var(--text-primary);
    font-size: 1.4rem;
    display: flex;
    align-items: baseline;
    gap: var(--spacing-sm);
  }
`;

export const PlayerTag = styled.span`
  color: var(--text-secondary);
  font-weight: normal;
  font-size: 1rem;
`;

export const PlayerStats = styled.div`
  display: flex;
  gap: var(--spacing-md);
  margin-bottom: var(--spacing-sm);
  flex-wrap: wrap;
`;

export const StatBadge = styled.span`
  padding: 4px 12px;
  border-radius: var(--radius-sm);
  font-size: 0.9rem;
`;

export const MMRBadge = styled(StatBadge)`
  background: var(--primary-gold);
  color: var(--bg-primary);
  font-weight: bold;
`;

export const RankBadge = styled(StatBadge)`
  background: var(--bg-tertiary);
  color: var(--text-primary);
  border: 1px solid var(--border-primary);
`;

export const WinsLosses = styled.span`
  color: var(--text-secondary);
  font-size: 0.9rem;
  padding: 4px 8px;
`;

export const QueueTime = styled.span`
  color: var(--primary-blue);
  font-weight: bold;
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
`;

// Queue Stats Section
export const QueueStats = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--spacing-sm);
`;

export const StatCard = styled.div`
  ${cardStyle}
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
`;

export const StatIcon = styled.div`
  width: 40px;
  height: 40px;
  border-radius: 50%;
  background: var(--bg-tertiary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.25rem;
`;

export const StatContent = styled.div`
  flex: 1;
`;

export const StatNumber = styled.span`
  display: block;
  font-size: 1.25rem; /* font-size-lg */
  font-weight: 700;
  color: var(--text-primary);
  margin-bottom: var(--spacing-xs);
`;

export const StatLabel = styled.span`
  font-size: 0.875rem;
  color: var(--text-secondary);
`;

// Table Section
export const TableSection = styled.div`
  flex: 1; /* Occupy remaining space */
  display: flex;
  flex-direction: column;
  gap: var(--spacing-sm);
`;

export const SectionHeader = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;

  h3 {
    margin: 0;
    color: var(--text-primary);
    font-size: 1.1rem;
  }
`;

export const RefreshButton = styled.button`
  background: var(--bg-tertiary);
  border: 1px solid var(--border-primary);
  color: var(--text-secondary);
  border-radius: var(--radius-sm);
  padding: var(--spacing-xs) var(--spacing-md);
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
  transition: all 0.2s;

  &:hover:not(:disabled) {
    color: var(--text-primary);
    border-color: var(--primary-gold);
  }

  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
`;

export const TableTabs = styled.div`
  display: flex;
  gap: var(--spacing-xs);
  border-bottom: 2px solid var(--border-primary);
  padding-bottom: 2px;
`;

export const TabButton = styled.button<{ $active: boolean }>`
  position: relative;
  background: ${({ $active }) => $active ? 'var(--bg-tertiary)' : 'transparent'};
  color: ${({ $active }) => $active ? 'var(--primary-gold)' : 'var(--text-secondary)'};
  border: none;
  border-bottom: 2px solid ${({ $active }) => $active ? 'var(--primary-gold)' : 'transparent'};
  padding: var(--spacing-sm) var(--spacing-md);
  margin-bottom: -4px;
  cursor: pointer;
  font-weight: 600;
  transition: all 0.2s;
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);

  &:hover {
    color: var(--primary-gold);
  }
`;

export const TableContainer = styled.div`
  ${cardStyle}
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  height: 400px; /* Fixed height for scroll */
`;

export const TableHeader = styled.div`
  display: flex;
  background: var(--bg-tertiary);
  padding: var(--spacing-sm) var(--spacing-md);
  font-weight: 600;
  color: var(--text-secondary);
  font-size: 0.875rem;
  border-bottom: 1px solid var(--border-primary);

  div {
    padding: 0 var(--spacing-xs);
  }
`;

export const TableBody = styled.div`
  overflow-y: auto;
  flex: 1;

  &::-webkit-scrollbar {
    width: 6px;
  }
  &::-webkit-scrollbar-track {
    background: rgba(0,0,0,0.1);
  }
  &::-webkit-scrollbar-thumb {
    background: var(--border-primary);
    border-radius: 3px;
  }
`;

export const TableRow = styled.div<{ $isCurrentPlayer?: boolean; $hasLol?: boolean }>`
  display: flex;
  padding: var(--spacing-sm) var(--spacing-md);
  border-bottom: 1px solid var(--border-primary);
  align-items: center;
  background: ${({ $isCurrentPlayer }) => $isCurrentPlayer ? 'rgba(200, 155, 60, 0.05)' : 'transparent'};
  border-left: 3px solid ${({ $isCurrentPlayer }) => $isCurrentPlayer ? 'var(--primary-gold)' : 'transparent'};
  transition: background 0.2s;

  &:hover {
    background: var(--bg-tertiary);
  }

  ${({ $hasLol }) => $hasLol && css`
    border-left-color: var(--success);
  `}
`;

// Column widths matches SCSS (approx)
export const ColPosition = styled.div` width: 40px; text-align: center; color: var(--text-secondary); font-weight: bold; `;
export const ColPlayer = styled.div` flex: 2; min-width: 150px; `;
export const ColLanes = styled.div` flex: 1.5; min-width: 120px; `;
export const ColMMR = styled.div` width: 60px; text-align: right; color: var(--primary-gold); font-weight: bold; `;
export const ColTime = styled.div` width: 80px; text-align: right; color: var(--text-secondary); font-family: monospace; `;
export const ColStatus = styled.div` width: 100px; text-align: center; `;
export const ColActions = styled.div` width: 120px; text-align: right; `;

export const PlayerName = styled.span`
  color: var(--text-primary);
  font-weight: 600;
  display: block;
`;

export const PlayerTagLine = styled.span`
  color: var(--text-secondary);
  font-size: 0.8rem;
`;

export const LaneDisplay = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
  font-size: 0.85rem;
  color: var(--text-secondary);
`;

export const QueueActionArea = styled.div`
  ${cardStyle}
  margin-top: var(--spacing-sm);
  text-align: center;
  padding: var(--spacing-lg);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  animation: ${fadeInUp} 0.6s ease-out 0.2s both;

  h3 {
    margin: 0 0 var(--spacing-xs) 0;
    color: var(--primary-gold);
    font-size: 1.5rem;
  }

  p {
    color: var(--text-secondary);
    margin-bottom: var(--spacing-lg);
  }
`;

export const Requirements = styled.div`
  display: flex;
  justify-content: center;
  gap: var(--spacing-lg);
  margin-bottom: var(--spacing-lg);
  flex-wrap: wrap;
`;

export const ReqItem = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  padding: var(--spacing-sm) var(--spacing-md);
  background: var(--bg-tertiary);
  border-radius: var(--radius-md);
  font-size: 0.875rem;
  font-weight: 600;
`;

export const CheckIcon = styled.div<{ $met: boolean }>`
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: ${({ $met }) => $met ? 'var(--success)' : 'var(--error)'};
  display: flex;
  align-items: center;
  justify-content: center;
  color: white;
  font-size: 10px;
`;

export const ActionButton = styled.button<{ $variant: 'join' | 'leave' }>`
  padding: var(--spacing-lg) var(--spacing-xl);
  border: none;
  border-radius: var(--radius-lg);
  font-size: 1.1rem;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.3s ease;
  display: inline-flex;
  align-items: center;
  gap: var(--spacing-md);
  min-width: 280px;
  justify-content: center;

  ${({ $variant }) => $variant === 'join' ? css`
    background: linear-gradient(135deg, var(--primary-gold) 0%, #d4af37 100%);
    color: var(--bg-primary);

    &:hover:not(:disabled) {
      transform: translateY(-3px);
      box-shadow: 0 8px 25px rgba(200, 155, 60, 0.4);
    }
  ` : css`
    background: linear-gradient(135deg, var(--error) 0%, #c0392b 100%);
    color: white;

    &:hover {
      transform: translateY(-3px);
      box-shadow: 0 8px 25px rgba(231, 76, 60, 0.4);
    }
  `}

  &:disabled {
    background: var(--bg-tertiary);
    color: var(--text-secondary);
    cursor: not-allowed;
    transform: none;
    box-shadow: none;
  }
`;

export const EmptyState = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--spacing-xl);
  color: var(--text-secondary);
  font-style: italic;

  i {
    font-size: 2rem;
    margin-bottom: var(--spacing-sm);
    opacity: 0.5;
  }
`;

// Additional styles for Discord table
export const ColLol = styled.div` flex: 1.5; min-width: 120px; `;
export const ColQueue = styled.div` width: 100px; text-align: center; `;

export const DiscordUserInfo = styled.div`
  display: flex;
  align-items: center;
  gap: 0.5rem;
`;

export const LolAccount = styled.div`
  display: flex;
  align-items: center;
`;

export const LinkedName = styled.span`
  color: var(--text-primary);
  font-weight: 500;
`;

export const NoLol = styled.div`
  opacity: 0.5;
`;

export const NotLinked = styled.span`
  color: var(--text-secondary);
  font-style: italic;
`;

export const StatusBadge = styled.span<{ $inQueue?: boolean; $online?: boolean; $offline?: boolean }>`
  display: inline-block;
  padding: 0.2em 0.7em;
  border-radius: 12px;
  font-size: 0.95em;
  font-weight: 500;
  background: ${({ $inQueue, $online, $offline }) => {
    if ($inQueue) return '#3b82f6';
    if ($online) return '#22c55e';
    if ($offline) return '#888';
    return '#23272e';
  }};
  color: #fff;
`;

export const QueueStatusBadge = styled.span<{ $inQueue?: boolean; $notInQueue?: boolean }>`
  color: ${({ $inQueue, $notInQueue }) => {
    if ($inQueue) return '#22c55e';
    if ($notInQueue) return '#888';
    return 'inherit';
  }};
  font-weight: ${({ $inQueue }) => $inQueue ? 'bold' : 'normal'};
`;

export const StaleIndicator = styled.span`
  position: absolute;
  top: -5px;
  right: -5px;
  background: #ff6b35;
  color: white;
  border-radius: 50%;
  width: 18px;
  height: 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  font-weight: bold;
  animation: ${pulse} 2s infinite;
`;

// Queue Action Area Styles
export const JoinQueueSection = styled.div`
  text-align: center;
  padding: var(--spacing-md);
  display: flex;
  flex-direction: column;
  align-items: center;
`;

export const QueueInfo = styled.div`
  margin-bottom: var(--spacing-md);
  width: 100%;
  text-align: center;

  h3 {
    font-size: 1.5rem;
    margin-bottom: var(--spacing-sm);
    color: var(--primary-gold);
    font-weight: 700;
  }

  p {
    font-size: 1rem;
    color: var(--text-secondary);
    margin-bottom: var(--spacing-md);
  }
`;

export const ButtonWrapper = styled.div`
  display: flex;
  justify-content: center;
  align-items: center;
  width: 100%;
  margin-top: var(--spacing-md);
  margin-bottom: var(--spacing-md);
`;

export const QueueButton = styled.button<{ $variant: 'join' | 'leave' }>`
  width: auto;
  min-width: 280px;
  max-width: 400px;
  padding: var(--spacing-lg) var(--spacing-xl);
  border: none;
  border-radius: var(--radius-lg);
  font-size: 1.1rem;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.3s ease;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--spacing-md);
  margin: 0 auto;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.15);

  ${({ $variant }) => $variant === 'join' ? css`
    background: linear-gradient(135deg, var(--primary-gold) 0%, #d4af37 100%);
    color: var(--bg-primary);

    &:hover:not(:disabled) {
      background: linear-gradient(135deg, #d4af37 0%, var(--primary-gold) 100%);
      transform: translateY(-3px);
      box-shadow: 0 8px 25px rgba(200, 155, 60, 0.4);
    }
  ` : css`
    background: linear-gradient(135deg, var(--error) 0%, #c0392b 100%);
    color: white;

    &:hover {
      background: linear-gradient(135deg, #c0392b 0%, var(--error) 100%);
      transform: translateY(-3px);
      box-shadow: 0 8px 25px rgba(231, 76, 60, 0.4);
    }
  `}

  &:disabled {
    background: var(--bg-tertiary);
    color: var(--text-secondary);
    cursor: not-allowed;
    transform: none;
    box-shadow: none;
  }

  i {
    font-size: 1.1rem;
  }
`;

export const DiscordStatusInfo = styled.div`
  margin-top: var(--spacing-md);
  padding: var(--spacing-md);
  background: var(--bg-tertiary);
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-primary);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
`;

export const StatusRow = styled.div`
  display: flex;
  justify-content: center;
  align-items: center;
  gap: var(--spacing-xl);
  flex-wrap: wrap;
`;

export const StatusItem = styled.div<{ $connected: boolean }>`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  padding: var(--spacing-sm) var(--spacing-md);
  border-radius: var(--radius-md);
  background: var(--bg-secondary);
  color: var(--text-secondary);
  font-size: 0.875rem;
  font-weight: 600;
  transition: all 0.3s ease;
  border: 1px solid var(--border-primary);
  min-width: 100px;
  justify-content: center;
  text-align: center;

  ${({ $connected }) => $connected && css`
    background: var(--bg-secondary);
    border-color: var(--success);
    box-shadow: 0 2px 8px rgba(39, 174, 96, 0.2);

    span {
      color: var(--success);
      font-weight: 700;
    }
  `}
`;

export const StatusIndicatorDot = styled.div`
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--error);
  transition: all 0.3s ease;
  flex-shrink: 0;
  margin-right: var(--spacing-xs);
`;

export const LcuInfoSection = styled.div`
  margin-top: var(--spacing-md);
  padding: var(--spacing-md);
  background: linear-gradient(135deg, rgba(52, 152, 219, 0.1) 0%, rgba(41, 128, 185, 0.1) 100%);
  border-radius: var(--radius-lg);
  border: 1px solid rgba(52, 152, 219, 0.2);
`;

export const LcuInfo = styled.div`
  h4 {
    color: var(--primary-blue);
    font-weight: 700;
    margin-bottom: var(--spacing-sm);
  }
`;

export const LcuDetails = styled.div``;

export const LolInfo = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  margin-bottom: var(--spacing-sm);

  .label {
    font-weight: 600;
    color: var(--text-primary);
  }

  .value {
    color: var(--primary-blue);
    font-weight: 600;
  }
`;

export const DiscordInfo = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  margin-bottom: var(--spacing-sm);

  .label {
    font-weight: 600;
    color: var(--text-primary);
  }

  .value {
    color: #7289da;
    font-weight: 600;
  }
`;

export const StatusInfo = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  color: var(--success);
  font-weight: 600;

  i {
    font-size: 1rem;
  }
`;

export const LcuWarning = styled.div`
  margin-top: var(--spacing-md);
  padding: var(--spacing-md);
  background: linear-gradient(135deg, rgba(231, 76, 60, 0.1) 0%, rgba(192, 57, 43, 0.1) 100%);
  border-radius: var(--radius-lg);
  border: 1px solid rgba(231, 76, 60, 0.2);
`;

export const WarningInfo = styled.div`
  h4 {
    color: var(--error);
    font-weight: 700;
    margin-bottom: var(--spacing-sm);
  }

  p {
    color: var(--text-secondary);
    margin: 0;
  }
`;

export const InQueueSection = styled.div`
  text-align: center;
  padding: var(--spacing-md);
  display: flex;
  flex-direction: column;
  align-items: center;
`;

export const QueueStatusInfo = styled.div`
  margin-bottom: var(--spacing-md);
  width: 100%;
  text-align: center;

  h3 {
    font-size: 1.5rem;
    margin-bottom: var(--spacing-sm);
    color: var(--primary-blue);
    font-weight: 700;
  }

  p {
    font-size: 1rem;
    color: var(--text-secondary);
    margin-bottom: var(--spacing-md);
  }
`;

export const QueueTimer = styled.div`
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--spacing-md);
  margin-bottom: var(--spacing-md);
  padding: var(--spacing-md);
  background: linear-gradient(135deg, rgba(52, 152, 219, 0.1) 0%, rgba(41, 128, 185, 0.1) 100%);
  border-radius: var(--radius-lg);
  border: 1px solid rgba(52, 152, 219, 0.2);

  i {
    font-size: 1.5rem;
    color: var(--primary-blue);
  }

  span {
    font-size: 1.5rem;
    font-weight: 700;
    color: var(--primary-blue);
  }
`;

// Spinning animation for refresh button
const spin = keyframes`
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
`;

export const RefreshButton = styled.button`
  background: var(--bg-tertiary);
  border: 1px solid var(--border-primary);
  color: var(--text-secondary);
  border-radius: var(--radius-sm);
  padding: var(--spacing-xs) var(--spacing-md);
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
  transition: all 0.2s;
  font-size: 1rem;

  &:hover:not(:disabled) {
    color: var(--text-primary);
    border-color: var(--primary-gold);
  }

  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }

  .spinning {
    animation: ${spin} 1s linear infinite;
  }
`;

// Action button for Discord table
export const DiscordActionButton = styled.button`
  background: var(--bg-tertiary);
  color: #fff;
  border: 1px solid #444;
  border-radius: 6px;
  padding: 0.2rem 0.8rem;
  margin-right: 0.3rem;
  cursor: pointer;
  font-size: 0.95em;
  transition: background 0.2s, color 0.2s;
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;

  &:hover {
    background: #3b82f6;
    color: #fff;
  }

  i {
    font-size: 0.9em;
  }
`;
