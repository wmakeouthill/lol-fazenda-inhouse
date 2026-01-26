// MatchFound Styles
// Migrated from MatchFound.scss - Cyberpunk/Retro Theme

import styled, { css, keyframes } from 'styled-components';

// --- Animations ---

const scanlines = keyframes`
  0% { transform: translateY(0); }
  100% { transform: translateY(100vh); }
`;

const fadeIn = keyframes`
  from { opacity: 0; }
  to { opacity: 1; }
`;

const slideIn = keyframes`
  from { transform: translateY(-20px); opacity: 0; }
  to { transform: translateY(0); opacity: 1; }
`;

const glitchBorder = keyframes`
  0%, 100% { border-color: #00f3ff; }
  50% { border-color: rgba(0, 243, 255, 0.5); }
`;

const neonPulse = keyframes`
  0%, 100% { text-shadow: 0 0 10px #00f3ff, 0 0 20px #00f3ff, 0 0 30px #00f3ff; }
  50% { text-shadow: 0 0 5px #00f3ff, 0 0 10px #00f3ff, 0 0 15px #00f3ff; }
`;

const currentPlayerGlow = keyframes`
  0%, 100% { box-shadow: 0 0 15px #ffff00; }
  50% { box-shadow: 0 0 25px #ffff00; }
`;

const pendingBlink = keyframes`
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
`;

const timerPulse = keyframes`
  0%, 100% { box-shadow: 0 0 20px #00f3ff, inset 0 0 20px rgba(0, 243, 255, 0.3); }
  50% { box-shadow: 0 0 30px #00f3ff, inset 0 0 30px rgba(0, 243, 255, 0.5); }
`;

const urgentPulse = keyframes`
  0%, 100% { box-shadow: 0 0 20px #ff0055, inset 0 0 20px rgba(255, 0, 85, 0.3); }
  50% { box-shadow: 0 0 30px #ff0055, inset 0 0 30px rgba(255, 0, 85, 0.5); }
`;

const acceptGlow = keyframes`
  0%, 100% { box-shadow: 0 0 20px #00ff41; }
  50% { box-shadow: 0 0 30px #00ff41; }
`;

const completePulse = keyframes`
  0%, 100% { opacity: 1; }
  50% { opacity: 0.8; }
`;

// --- Constants ---
const PIXEL_FONT = "'Press Start 2P', 'Courier New', monospace";
const CYBER_BLUE = '#00f3ff';
const CYBER_PINK = '#ff00ff';
const CYBER_GREEN = '#00ff41';
const CYBER_YELLOW = '#ffff00';
const CYBER_RED = '#ff0055';
const NEON_BLUE = '#3498db';
const DARK_BG = '#0a0a0f';
const DARK_PANEL = '#1a1a2e';

// --- Styled Components ---

export const Overlay = styled.div`
  position: fixed;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  background: ${DARK_BG};
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 10000;
  animation: ${fadeIn} 0.3s ease;

  // Scanlines CRT effect
  &::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background: repeating-linear-gradient(
      0deg,
      rgba(0, 0, 0, 0.15),
      rgba(0, 0, 0, 0.15) 1px,
      transparent 1px,
      transparent 2px
    );
    pointer-events: none;
    z-index: 2;
    animation: ${scanlines} 8s linear infinite;
  }
`;

export const Modal = styled.div`
  background: linear-gradient(135deg, ${DARK_PANEL} 0%, #16213e 50%, #0f3460 100%);
  border: 4px solid ${CYBER_BLUE};
  border-radius: 4px;
  padding: 1rem;
  padding-bottom: 1.5rem;
  max-width: 1200px;
  width: 98%;
  max-height: 90vh;
  overflow-y: auto;
  overflow-x: hidden;
  box-shadow:
    0 0 20px ${CYBER_BLUE},
    0 0 40px rgba(0, 243, 255, 0.5),
    inset 0 0 60px rgba(0, 243, 255, 0.1);
  animation: ${slideIn} 0.4s ease, ${glitchBorder} 0.1s infinite;
  position: relative;
  display: flex;
  flex-direction: column;
  font-family: ${PIXEL_FONT};
  image-rendering: pixelated;

  &::after {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background-image:
      linear-gradient(rgba(0, 243, 255, 0.03) 2px, transparent 2px),
      linear-gradient(90deg, rgba(0, 243, 255, 0.03) 2px, transparent 2px);
    background-size: 50px 50px;
    pointer-events: none;
    z-index: 0;
  }
`;

export const Header = styled.div`
  text-align: center;
  margin-bottom: 0.8rem;
  position: relative;
  z-index: 1;
  flex-shrink: 0;

  h2 {
    font-family: ${PIXEL_FONT};
    font-size: 1.2rem; // Adjusted for readability
    color: ${CYBER_BLUE};
    text-transform: uppercase;
    margin: 0;
    text-shadow:
      0 0 10px ${CYBER_BLUE},
      0 0 20px ${CYBER_BLUE},
      0 0 30px ${CYBER_BLUE},
      2px 2px 0 ${CYBER_PINK};
    animation: ${neonPulse} 1.5s ease-in-out infinite;
    letter-spacing: 2px;
  }
`;

export const TeamsContainer = styled.div`
  display: flex;
  gap: 0.8rem;
  position: relative;
  z-index: 1;
  flex-grow: 0;
  flex-shrink: 0;
  overflow-y: visible;
  overflow-x: hidden;
  max-height: 50vh;

  &::-webkit-scrollbar {
    width: 8px;
  }
  &::-webkit-scrollbar-track {
    background: rgba(0, 0, 0, 0.3);
    border: 1px solid ${CYBER_BLUE};
  }
  &::-webkit-scrollbar-thumb {
    background: ${CYBER_BLUE};
    box-shadow: 0 0 10px ${CYBER_BLUE};
  }
`;

export const VsDivider = styled.div`
  display: flex;
  align-items: center;
  justify-content: center;
  
  span {
    font-family: ${PIXEL_FONT};
    font-size: 1.5rem;
    color: #fff;
    text-shadow: 0 0 10px ${CYBER_PINK};
  }
`;

export const TeamSection = styled.div<{ $side: 'blue' | 'red' }>`
  flex: 1;
  display: flex;
  flex-direction: column;
  border: 3px solid;
  border-radius: 4px;
  padding: 0.6rem;
  position: relative;
  min-width: 0;

  ${({ $side }) => $side === 'blue' ? css`
    border-color: ${NEON_BLUE};
    background: linear-gradient(180deg, rgba(52, 152, 219, 0.1), rgba(41, 128, 185, 0.05));
    box-shadow: 0 0 20px rgba(52, 152, 219, 0.3), inset 0 0 30px rgba(52, 152, 219, 0.1);
  ` : css`
    border-color: ${CYBER_RED};
    background: linear-gradient(180deg, rgba(255, 0, 85, 0.1), rgba(200, 0, 60, 0.05));
    box-shadow: 0 0 20px rgba(255, 0, 85, 0.3), inset 0 0 30px rgba(255, 0, 85, 0.1);
  `}
`;

export const TeamHeader = styled.div<{ $side: 'blue' | 'red' }>`
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.4rem 0.6rem;
  border-bottom: 2px solid ${({ $side }) => $side === 'blue' ? NEON_BLUE : CYBER_RED};
  margin-bottom: 0.6rem;
  background: rgba(0, 0, 0, 0.3);

  h3 {
    font-family: ${PIXEL_FONT};
    font-size: 0.8rem;
    margin: 0;
    text-transform: uppercase;
    letter-spacing: 1px;
    color: ${({ $side }) => $side === 'blue' ? NEON_BLUE : CYBER_RED};
    text-shadow: 0 0 5px currentColor, 2px 2px 0 rgba(0, 0, 0, 0.8);
  }
`;

export const TeamStart = styled.span`
  font-family: ${PIXEL_FONT};
  font-size: 0.8rem;
  color: ${CYBER_GREEN};
  text-shadow: 0 0 5px ${CYBER_GREEN};
`;

export const PlayersList = styled.div`
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  overflow-y: auto;
  flex-grow: 1;
`;

export const PlayerCard = styled.div<{
    $isCurrent?: boolean;
    $accepted?: boolean;
    $declined?: boolean;
}>`
  display: flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.4rem;
  min-height: 60px;
  background: rgba(0, 0, 0, 0.4);
  border: 2px solid rgba(255, 255, 255, 0.1);
  border-radius: 2px;
  transition: all 0.2s ease;

  &:hover {
    border-color: ${CYBER_BLUE};
    box-shadow: 0 0 10px ${CYBER_BLUE};
    transform: translateX(4px);
  }

  ${({ $isCurrent }) => $isCurrent && css`
    border-color: ${CYBER_YELLOW};
    background: rgba(255, 255, 0, 0.15);
    box-shadow: 0 0 15px ${CYBER_YELLOW};
    animation: ${currentPlayerGlow} 2s ease-in-out infinite;
  `}

  ${({ $accepted }) => $accepted && css`
    border-color: ${CYBER_GREEN};
    background: rgba(0, 255, 65, 0.1);
  `}

  ${({ $declined }) => $declined && css`
    border-color: ${CYBER_RED};
    background: rgba(255, 0, 85, 0.1);
    opacity: 0.6;
  `}
`;

export const AcceptanceStatus = styled.div<{ $status: 'pending' | 'accepted' | 'declined' | 'timeout' }>`
  width: 20px;
  height: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 2px solid;
  border-radius: 2px;
  flex-shrink: 0;
  font-size: 0.5rem;
  font-weight: bold;

  ${({ $status }) => {
        switch ($status) {
            case 'accepted':
                return css`
          border-color: ${CYBER_GREEN}; 
          background: rgba(0, 255, 65, 0.3);
          box-shadow: 0 0 10px ${CYBER_GREEN};
        `;
            case 'declined':
            case 'timeout':
                return css`
          border-color: ${CYBER_RED};
          background: rgba(255, 0, 85, 0.3);
        `;
            default:
                return css`
          border-color: #95a5a6;
          background: rgba(149, 165, 166, 0.2);
          animation: ${pendingBlink} 1.5s ease-in-out infinite;
        `;
        }
    }}
`;

export const PlayerAvatar = styled.div`
  width: 40px;
  height: 40px;
  border: 2px solid rgba(255, 255, 255, 0.3);
  border-radius: 2px;
  overflow: hidden;
  flex-shrink: 0;
  background: rgba(0, 0, 0, 0.5);

  img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    image-rendering: pixelated;
  }
`;

export const PlayerInfo = styled.div`
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  min-width: 0;
`;

export const PlayerMainInfo = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
`;

export const PlayerName = styled.span`
  font-family: ${PIXEL_FONT};
  font-size: 0.7rem;
  font-weight: bold;
  color: #ecf0f1;
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
  text-shadow: 1px 1px 0 rgba(0, 0, 0, 0.8);
`;

export const LaneBadge = styled.span<{ $type: 'primary' | 'secondary' | 'autofill' }>`
  font-family: ${PIXEL_FONT};
  font-size: 0.5rem;
  padding: 0.1rem 0.2rem;
  border-radius: 2px;
  border: 1px solid;
  text-transform: uppercase;
  font-weight: bold;
  
  ${({ $type }) => {
        switch ($type) {
            case 'primary': return css`background: rgba(46, 204, 113, 0.3); border-color: ${CYBER_GREEN}; color: ${CYBER_GREEN}; box-shadow: 0 0 5px ${CYBER_GREEN};`;
            case 'secondary': return css`background: rgba(52, 152, 219, 0.3); border-color: ${CYBER_BLUE}; color: ${CYBER_BLUE};`;
            case 'autofill': return css`background: rgba(231, 76, 60, 0.3); border-color: ${CYBER_RED}; color: ${CYBER_RED};`;
        }
    }}
`;

export const PlayerMMR = styled.span`
  font-family: ${PIXEL_FONT};
  font-size: 0.6rem;
  color: ${CYBER_YELLOW};
  font-weight: bold;
  text-shadow: 0 0 5px ${CYBER_YELLOW};
`;

export const PlayerLanes = styled.div`
  display: flex;
  gap: 0.2rem;
  align-items: center;
  font-size: 0.6rem;
  
  span { font-family: ${PIXEL_FONT}; }
`;

export const AssignedLane = styled.span<{ $autofill?: boolean }>`
  color: ${({ $autofill }) => $autofill ? CYBER_RED : CYBER_GREEN};
  text-shadow: 0 0 3px ${({ $autofill }) => $autofill ? CYBER_RED : CYBER_GREEN};
`;

export const AcceptPhase = styled.div`
  margin-top: 1rem;
`;

export const InfoRow = styled.div`
  display: flex;
  gap: 0.6rem;
  justify-content: space-between;
  margin-bottom: 0.6rem;
  align-items: stretch;
`;

export const MatchBalance = styled.div`
  flex: 1;
  padding: 0.4rem;
  background: rgba(0, 0, 0, 0.5);
  border: 2px solid ${CYBER_BLUE};
  border-radius: 4px;
`;

export const AcceptanceProgress = styled.div`
  flex: 1;
  padding: 0.4rem;
  background: rgba(0, 0, 0, 0.5);
  border: 2px solid ${CYBER_GREEN};
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
`;

export const ProgressHeader = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;
`;

export const ProgressText = styled.span`
  font-family: ${PIXEL_FONT};
  font-size: 0.6rem;
  color: ${CYBER_GREEN};
`;

export const ProgressBar = styled.div`
  width: 100%;
  height: 8px;
  background: rgba(0, 0, 0, 0.5);
  border: 1px solid ${CYBER_GREEN};
  border-radius: 2px;
  overflow: hidden;
`;

export const ProgressFill = styled.div<{ $percent: number; $complete?: boolean }>`
  height: 100%;
  width: ${({ $percent }) => $percent}%;
  background: linear-gradient(90deg, ${CYBER_GREEN}, ${CYBER_BLUE});
  transition: width 0.3s ease;
  box-shadow: 0 0 10px ${CYBER_GREEN};
  
  ${({ $complete }) => $complete && css`
    background: ${CYBER_GREEN};
    animation: ${completePulse} 0.5s ease-in-out infinite;
  `}
`;

export const CountdownTimer = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.4rem;
  margin-bottom: 0.6rem;
`;

export const TimerCircle = styled.div<{ $urgent?: boolean }>`
  width: 80px;
  height: 80px;
  border: 4px solid ${CYBER_BLUE};
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle, rgba(0, 243, 255, 0.2), transparent);
  box-shadow: 0 0 20px ${CYBER_BLUE}, inset 0 0 20px rgba(0, 243, 255, 0.3);
  animation: ${timerPulse} 1s ease-in-out infinite;
  
  font-family: ${PIXEL_FONT};
  font-size: 1.5rem;
  font-weight: bold;
  color: ${CYBER_BLUE};
  text-shadow: 0 0 10px ${CYBER_BLUE};

  ${({ $urgent }) => $urgent && css`
    border-color: ${CYBER_RED};
    color: ${CYBER_RED};
    box-shadow: 0 0 20px ${CYBER_RED}, inset 0 0 20px rgba(255, 0, 85, 0.3);
    animation: ${urgentPulse} 0.5s ease-in-out infinite;
    text-shadow: 0 0 10px ${CYBER_RED};
  `}
`;

export const ActionButtons = styled.div`
  display: flex;
  gap: 0.6rem;
  justify-content: center;
  margin-top: 0.6rem;
  margin-bottom: 0.6rem;
  position: relative;
  z-index: 100;
`;

export const ActionButton = styled.button<{ $variant: 'accept' | 'decline' }>`
  font-family: ${PIXEL_FONT};
  padding: 0.5rem 1.2rem;
  border: 3px solid;
  border-radius: 4px;
  font-size: 0.8rem;
  font-weight: 700;
  text-transform: uppercase;
  cursor: pointer;
  transition: all 0.2s ease;
  letter-spacing: 1px;
  text-shadow: 2px 2px 0 rgba(0, 0, 0, 0.8);
  image-rendering: pixelated;
  display: flex;
  align-items: center;
  gap: 8px;

  &:hover { transform: translateY(-2px) scale(1.05); }
  &:active { transform: translateY(0) scale(0.98); }

  ${({ $variant }) => $variant === 'accept' ? css`
    background: ${CYBER_GREEN};
    color: ${DARK_BG};
    border-color: ${CYBER_GREEN};
    box-shadow: 0 0 20px ${CYBER_GREEN}, 0 4px 0 #00cc33;
    animation: ${acceptGlow} 2s ease-in-out infinite;
    
    &:hover { box-shadow: 0 0 30px ${CYBER_GREEN}, 0 6px 0 #00cc33; }
  ` : css`
    background: ${CYBER_RED};
    color: white;
    border-color: ${CYBER_RED};
    box-shadow: 0 0 20px ${CYBER_RED}, 0 4px 0 #cc0044;
    
    &:hover { box-shadow: 0 0 30px ${CYBER_RED}, 0 6px 0 #cc0044; }
  `}
`;

export const ProfileIcon = styled.img`
  width: 100%;
  height: 100%;
  object-fit: cover;
  image-rendering: pixelated;
`;

export const TimerMessage = styled.div`
  display: flex;
  justify-content: center;
  p {
    font-family: ${PIXEL_FONT};
    font-size: 0.8rem;
    margin: 0;
    color: #bdc3c7;
    text-shadow: 1px 1px 0 rgba(0, 0, 0, 0.8);
  }
`;

export const BalanceHeader = styled.div`
  text-align: center;
  h4 {
    font-family: ${PIXEL_FONT};
    font-size: 0.8rem;
    color: ${CYBER_BLUE};
    margin: 0;
    text-transform: uppercase;
    text-shadow: 0 0 5px ${CYBER_BLUE};
  }
`;
