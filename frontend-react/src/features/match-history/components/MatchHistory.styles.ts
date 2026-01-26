// MatchHistory Styles
// Migrated from MatchHistory.scss

import styled, { css, keyframes } from 'styled-components';

const pulse = keyframes`
  0% { transform: scale(1); box-shadow: 0 0 0 0 rgba(52, 152, 219, 0.7); }
  70% { transform: scale(1.01); box-shadow: 0 0 0 10px rgba(52, 152, 219, 0); }
  100% { transform: scale(1); box-shadow: 0 0 0 0 rgba(52, 152, 219, 0); }
`;

const glow = keyframes`
  from { box-shadow: 0 0 5px #ffd700, 0 0 10px #ffd700; }
  to { box-shadow: 0 0 15px #ffd700, 0 0 20px #ffd700; }
`;

export const Container = styled.div`
  padding: 20px;
  background: var(--bg-primary);
  min-height: 100vh;
  color: var(--primary-gold);
  width: 100%;
  max-width: 1400px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
`;

export const Header = styled.div`
  text-align: center;
  margin-bottom: 20px;

  h2 {
    font-size: 2rem;
    font-weight: 700;
    margin-bottom: 20px;
    background: linear-gradient(45deg, var(--primary-gold), #f0e6d2);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }
`;

export const TabsContainer = styled.div`
  background: rgba(16, 29, 53, 0.8);
  border-radius: 12px;
  padding: 20px;
  border: 1px solid rgba(200, 155, 60, 0.2);
  margin-bottom: 20px;
`;

export const TabsNav = styled.div`
  display: flex;
  gap: 10px;
  margin-bottom: 20px;
`;

export const TabButton = styled.button<{ $active?: boolean }>`
  flex: 1;
  padding: 12px 20px;
  background: rgba(30, 35, 47, 0.6);
  border: 2px solid transparent;
  border-radius: 8px;
  color: #a09b8c;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.3s ease;

  &:hover {
    border-color: rgba(200, 155, 60, 0.3);
    color: var(--primary-gold);
    transform: translateY(-2px);
  }

  ${({ $active }) => $active && css`
    background: linear-gradient(135deg, rgba(200, 155, 60, 0.2), rgba(240, 230, 210, 0.1));
    border-color: var(--primary-gold);
    color: #f0e6d2;
    transform: translateY(-2px);
    box-shadow: 0 4px 15px rgba(200, 155, 60, 0.3);
  `}
`;

export const StatSummary = styled.div`
  display: flex;
  justify-content: center;
  gap: 30px;

  span {
    padding: 8px 16px;
    background: rgba(16, 29, 53, 0.6);
    border-radius: 6px;
    border: 1px solid rgba(200, 155, 60, 0.3);
    font-weight: 600;
  }
`;

export const SummaryGrid = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 16px;
  margin-bottom: 24px;
`;

export const SummaryCard = styled.div`
  background: rgba(16, 29, 53, 0.6);
  border: 1px solid rgba(200, 155, 60, 0.3);
  border-radius: 8px;
  padding: 16px;
  text-align: center;
`;

export const SummaryValue = styled.span<{ $positive?: boolean; $negative?: boolean }>`
  display: block;
  font-size: 18px;
  font-weight: 700;
  color: #f0e6d2;
  margin-bottom: 4px;

  ${({ $positive }) => $positive && css`color: #27ae60;`}
  ${({ $negative }) => $negative && css`color: #e74c3c;`}
`;

export const SummaryLabel = styled.span`
  font-size: 12px;
  color: #a09b8c;
`;

export const MatchList = styled.div`
  background: #1e2328;
  border: 1px solid rgba(200, 155, 60, 0.3);
  border-radius: 8px;
  overflow: hidden;
  margin-bottom: 20px;
  width: 100%;
`;

export const MatchItem = styled.div<{ $win?: boolean; $loss?: boolean }>`
  display: grid;
  grid-template-columns: 80px 1fr 120px 150px 80px 100px 40px;
  align-items: center;
  gap: 20px;
  padding: 16px 24px;
  border-bottom: 1px solid rgba(200, 155, 60, 0.1);
  transition: all 0.3s ease;
  background: rgba(16, 29, 53, 0.4);
  position: relative;
  min-height: 80px;

  &:hover {
    background: rgba(30, 35, 47, 0.6);
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
  }

  &:last-child {
    border-bottom: none;
  }

  ${({ $win }) => $win && css`
    border-left: 4px solid #27ae60;
    background: linear-gradient(90deg, rgba(39, 174, 96, 0.1) 0%, rgba(16, 29, 53, 0.4) 10%);
    &:hover { background: linear-gradient(90deg, rgba(39, 174, 96, 0.15) 0%, rgba(30, 35, 47, 0.6) 10%); }
  `}

  ${({ $loss }) => $loss && css`
    border-left: 4px solid #e74c3c;
    background: linear-gradient(90deg, rgba(231, 76, 60, 0.1) 0%, rgba(16, 29, 53, 0.4) 10%);
    &:hover { background: linear-gradient(90deg, rgba(231, 76, 60, 0.15) 0%, rgba(30, 35, 47, 0.6) 10%); }
  `}
`;

export const ResultIndicator = styled.div<{ $win?: boolean }>`
  width: 36px;
  height: 36px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 16px;
  border: 2px solid rgba(255, 255, 255, 0.2);
  background: ${({ $win }) => $win ? '#27ae60' : '#e74c3c'};
  color: white;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.5);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.3);
`;

export const MatchResult = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
`;

export const MatchType = styled.span`
  font-size: 11px;
  color: #c9aa71;
  font-weight: 600;
  text-transform: uppercase;
`;

export const MatchDuration = styled.span`
  font-size: 11px;
  color: #a09b8c;
`;

export const ChampionInfo = styled.div`
  display: flex;
  align-items: center;
  gap: 16px;
`;

export const ChampionIcon = styled.div`
  width: 52px;
  height: 52px;
  border-radius: 8px;
  border: 2px solid rgba(200, 155, 60, 0.4);
  overflow: hidden;
  position: relative;

  img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
`;

export const ChampionLevel = styled.span`
  position: absolute;
  bottom: 0;
  right: 0;
  background: rgba(0, 0, 0, 0.8);
  color: #f0e6d2;
  font-size: 11px;
  padding: 1px 4px;
  border-top-left-radius: 4px;
`;

export const ChampionDetails = styled.div`
  display: flex;
  flex-direction: column;
`;

export const ChampionName = styled.span`
  font-weight: 700;
  color: #f0e6d2;
  font-size: 16px;
`;

export const LaneName = styled.span`
  font-size: 12px;
  color: #c89b3c;
  text-transform: uppercase;
`;

export const KdaSection = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
`;

export const KdaStats = styled.span`
  font-weight: 700;
  color: #f0e6d2;
  font-size: 16px;
`;

export const KdaRatio = styled.span`
  font-size: 12px;
  color: #c9aa71;
  background: rgba(200, 155, 60, 0.1);
  padding: 2px 8px;
  border-radius: 4px;
  border: 1px solid rgba(200, 155, 60, 0.3);
`;

export const BadgeContainer = styled.div`
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: 4px;
`;

export const Badge = styled.span<{ $type: 'double' | 'triple' | 'quadra' | 'penta' | 'firstblood' }>`
  font-size: 9px;
  padding: 2px 4px;
  border-radius: 3px;
  font-weight: 700;
  text-transform: uppercase;

  ${({ $type }) => {
        switch ($type) {
            case 'double': return css`background: rgba(0, 150, 200, 0.2); color: #0096c8; border: 1px solid #0096c8;`;
            case 'triple': return css`background: rgba(0, 200, 100, 0.2); color: #00c864; border: 1px solid #00c864;`;
            case 'quadra': return css`background: rgba(255, 140, 0, 0.2); color: #ff8c00; border: 1px solid #ff8c00;`;
            case 'penta': return css`
        background: rgba(255, 215, 0, 0.3); 
        color: #ffd700; 
        border: 1px solid #ffd700;
        animation: ${glow} 2s infinite alternate;
      `;
            case 'firstblood': return css`background: rgba(220, 20, 60, 0.2); color: #dc143c; border: 1px solid #dc143c;`;
        }
    }}
`;

export const ItemsGrid = styled.div`
  display: grid;
  grid-template-columns: repeat(3, 32px);
  gap: 2px;
  width: 100px;
`;

export const ItemSlot = styled.div`
  width: 32px;
  height: 32px;
  background: rgba(15, 20, 25, 0.9);
  border: 1px solid rgba(200, 155, 60, 0.3);
  border-radius: 4px;
  overflow: hidden;

  img {
    width: 100%;
    height: 100%;
  }
`;

export const LootChange = styled.span<{ $positive?: boolean }>`
  font-weight: 700;
  font-size: 13px;
  padding: 4px 8px;
  border-radius: 4px;
  color: ${({ $positive }) => $positive ? '#00ff88' : '#ff6b6b'};
  background: ${({ $positive }) => $positive ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 107, 107, 0.1)'};
  border: 1px solid ${({ $positive }) => $positive ? 'rgba(0, 255, 136, 0.3)' : 'rgba(255, 107, 107, 0.3)'};
`;

export const ExpandButton = styled.button<{ $expanded?: boolean }>`
  background: transparent;
  border: none;
  color: var(--text-secondary);
  cursor: pointer;
  transition: transform 0.3s;
  ${({ $expanded }) => $expanded && css`transform: rotate(180deg);`}
  
  &:hover {
    color: var(--primary-gold);
  }
`;

export const ExpandedDetails = styled.div`
  grid-column: 1 / -1;
  border-top: 1px solid rgba(200, 155, 60, 0.1);
  padding: 20px 0;
  background: rgba(10, 20, 30, 0.3);
`;

export const TeamHeader = styled.div<{ $win?: boolean }>`
  display: flex;
  justify-content: space-between;
  padding: 10px;
  background: ${({ $win }) => $win ? 'rgba(39, 174, 96, 0.1)' : 'rgba(231, 76, 60, 0.1)'};
  border-left: 4px solid ${({ $win }) => $win ? '#27ae60' : '#e74c3c'};
  margin-bottom: 10px;
  color: #f0e6d2;
  font-weight: 700;
`;

export const TeamContainer = styled.div`
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
`;

export const TeamColumn = styled.div``;

export const PlayerRow = styled.div<{ $isMe?: boolean }>`
  display: flex;
  align-items: center;
  padding: 8px;
  background: ${({ $isMe }) => $isMe ? 'rgba(200, 155, 60, 0.1)' : 'transparent'};
  border-left: 3px solid ${({ $isMe }) => $isMe ? 'var(--primary-gold)' : 'transparent'};
  margin-bottom: 4px;
  
  img {
    width: 30px;
    height: 30px;
    border-radius: 4px;
    margin-right: 10px;
  }
`;

export const PlayerName = styled.span<{ $isMe?: boolean }>`
  color: ${({ $isMe }) => $isMe ? 'var(--primary-gold)' : '#a09b8c'};
  font-weight: ${({ $isMe }) => $isMe ? '700' : '400'};
  margin-left: 10px;
  flex: 1;
`;

export const KdaMinimal = styled.span`
  font-family: monospace;
  color: #f0e6d2;
`;

export const LoadMoreButton = styled.button`
  background: var(--bg-tertiary);
  color: var(--text-secondary);
  border: 1px solid var(--border-primary);
  padding: 10px 20px;
  border-radius: 4px;
  cursor: pointer;
  margin: 20px auto;
  display: block;
  
  &:hover {
    border-color: var(--primary-gold);
    color: var(--primary-gold);
  }
`;
