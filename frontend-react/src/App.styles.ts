// App Component Styles
// Migrated from Angular app.scss - Cyberpunk/LoL Theme

import styled, { keyframes, css } from 'styled-components';

// ============================================================================
// ANIMATIONS
// ============================================================================

const glowPulse = keyframes`
  0%, 100% {
    text-shadow: 0 0 10px var(--lol-gold), 2px 2px 0 var(--cyber-pink), -1px -1px 0 var(--cyber-blue);
  }
  50% {
    text-shadow: 0 0 20px var(--lol-gold), 2px 2px 0 var(--cyber-pink), -1px -1px 0 var(--cyber-blue), 0 0 30px rgba(200, 170, 110, 0.5);
  }
`;

const statusPulse = keyframes`
  0%, 100% {
    box-shadow: 0 0 15px rgba(0, 255, 65, 0.3);
  }
  50% {
    box-shadow: 0 0 25px rgba(0, 255, 65, 0.6);
  }
`;

const navGlow = keyframes`
  0% { opacity: 0.3; }
  50% { opacity: 0.8; }
  100% { opacity: 0.3; }
`;

const activePulse = keyframes`
  0%, 100% {
    opacity: 0.5;
    transform: scale(1);
  }
  50% {
    opacity: 1;
    transform: scale(1.02);
  }
`;

// ============================================================================
// APP CONTAINER
// ============================================================================

export const AppContainer = styled.div`
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: linear-gradient(135deg, var(--dark-panel) 0%, #16213e 50%, #0f3460 100%);
  color: var(--text-primary);
  position: relative;

  /* Scan lines effect (cyberpunk) */
  &::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background: repeating-linear-gradient(
      0deg,
      rgba(0, 0, 0, 0.1),
      rgba(0, 0, 0, 0.1) 1px,
      transparent 1px,
      transparent 3px
    );
    pointer-events: none;
    z-index: 0;
  }

  > * {
    position: relative;
    z-index: 1;
  }
`;

// ============================================================================
// HEADER
// ============================================================================

export const AppHeader = styled.header`
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--spacing-lg) var(--spacing-xl);
  background: linear-gradient(135deg, var(--dark-panel) 0%, #16213e 50%, #0f3460 100%);
  border-bottom: 2px solid var(--cyber-blue);
  backdrop-filter: blur(20px);
  box-shadow: 0 0 20px rgba(0, 243, 255, 0.3), 0 4px 12px rgba(0, 0, 0, 0.5);
  position: relative;
  font-family: var(--font-pixel);

  /* Scan lines effect */
  &::after {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background: repeating-linear-gradient(
      0deg,
      rgba(0, 0, 0, 0.15),
      rgba(0, 0, 0, 0.15) 1px,
      transparent 1px,
      transparent 2px
    );
    pointer-events: none;
    z-index: 1;
  }

  > * {
    position: relative;
    z-index: 2;
  }
`;

export const LogoSection = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
`;

export const Title = styled.h1`
  font-size: 2rem;
  font-weight: 700;
  font-family: var(--font-pixel);
  color: var(--lol-gold);
  text-shadow: 0 0 10px var(--lol-gold), 2px 2px 0 var(--cyber-pink), -1px -1px 0 var(--cyber-blue);
  margin: 0;
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  letter-spacing: 1px;
  animation: ${glowPulse} 3s ease-in-out infinite;
`;

export const Version = styled.span`
  background: var(--bg-tertiary);
  color: var(--text-secondary);
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  font-size: 12px;
  font-weight: 500;
  font-family: var(--font-primary);
`;

export const UserSection = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-lg);
`;

export const PlayerInfo = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
`;

export const ProfileIcon = styled.img`
  width: 48px;
  height: 48px;
  border-radius: 50%;
  border: 2px solid var(--primary-gold);
  box-shadow: var(--shadow-sm);
`;

export const PlayerDetails = styled.div`
  display: flex;
  flex-direction: column;

  .summoner-name {
    font-weight: 600;
    font-size: 16px;
    color: var(--text-primary);
    font-family: var(--font-primary);
  }

  .mmr {
    font-size: 14px;
    color: var(--primary-gold);
    font-weight: 500;
    font-family: var(--font-primary);
  }

  .rank {
    font-size: 12px;
    color: var(--text-secondary);
    font-family: var(--font-primary);
  }
`;

export const StatusIndicators = styled.div`
  display: flex;
  gap: var(--spacing-md);
  align-items: center;
  font-family: var(--font-pixel);
`;

interface StatusProps {
    $connected?: boolean;
}

export const Status = styled.div<StatusProps>`
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
  padding: var(--spacing-xs) var(--spacing-md);
  border-radius: var(--radius-lg);
  font-size: 0.45rem;
  font-weight: 500;
  transition: var(--transition-fast);
  border: 2px solid transparent;
  box-shadow: 0 0 10px rgba(0, 0, 0, 0.3);

  ${({ $connected }) => $connected ? css`
    background: rgba(0, 255, 65, 0.15);
    color: var(--cyber-green);
    border-color: var(--cyber-green);
    box-shadow: 0 0 15px rgba(0, 255, 65, 0.3);
    text-shadow: 0 0 5px var(--cyber-green);
    animation: ${statusPulse} 2s ease-in-out infinite;
  ` : css`
    background: rgba(255, 0, 85, 0.15);
    color: var(--cyber-red);
    border-color: var(--cyber-red);
    box-shadow: 0 0 15px rgba(255, 0, 85, 0.3);
    text-shadow: 0 0 5px var(--cyber-red);
  `}
`;

// ============================================================================
// NAVIGATION
// ============================================================================

export const NavButtons = styled.nav`
  display: flex;
  gap: var(--spacing-sm);
  padding: var(--spacing-lg) var(--spacing-xl);
  background: linear-gradient(135deg, rgba(26, 26, 46, 0.9) 0%, rgba(15, 52, 96, 0.8) 100%);
  border-bottom: 2px solid rgba(0, 243, 255, 0.5);
  margin-bottom: 0px !important;
  font-family: var(--font-pixel);
  position: relative;

  /* Glow effect on border */
  &::before {
    content: '';
    position: absolute;
    bottom: -2px;
    left: 0;
    right: 0;
    height: 2px;
    background: linear-gradient(90deg,
      transparent 0%,
      var(--cyber-blue) 25%,
      var(--cyber-pink) 50%,
      var(--cyber-blue) 75%,
      transparent 100%
    );
    animation: ${navGlow} 3s linear infinite;
  }
`;

interface NavButtonProps {
    $active?: boolean;
}

export const NavButton = styled.button<NavButtonProps>`
  padding: var(--spacing-md) var(--spacing-lg);
  border: 2px solid rgba(0, 243, 255, 0.3);
  background: linear-gradient(135deg, rgba(0, 243, 255, 0.05) 0%, rgba(255, 0, 255, 0.02) 100%);
  color: var(--cyber-blue);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all 0.3s ease;
  font-weight: 500;
  font-size: 0.48rem;
  font-family: var(--font-pixel);
  text-shadow: 0 0 5px currentColor;
  box-shadow: 0 0 10px rgba(0, 243, 255, 0.1);
  position: relative;
  overflow: hidden;

  /* Hover glow effect */
  &::before {
    content: '';
    position: absolute;
    top: 50%;
    left: 50%;
    width: 0;
    height: 0;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(0, 243, 255, 0.3) 0%, transparent 70%);
    transform: translate(-50%, -50%);
    transition: width 0.4s ease, height 0.4s ease;
  }

  &:hover {
    border-color: var(--cyber-blue);
    background: linear-gradient(135deg, rgba(0, 243, 255, 0.15) 0%, rgba(255, 0, 255, 0.08) 100%);
    color: #fff;
    transform: translateY(-2px);
    box-shadow: 0 0 20px var(--cyber-blue), 0 4px 12px rgba(0, 0, 0, 0.4);

    &::before {
      width: 300px;
      height: 300px;
    }
  }

  ${({ $active }) => $active && css`
    border-color: var(--lol-gold);
    background: linear-gradient(135deg, rgba(200, 170, 110, 0.25) 0%, rgba(255, 215, 0, 0.15) 100%);
    color: var(--lol-gold);
    box-shadow: 0 0 25px rgba(200, 170, 110, 0.5), 0 0 15px rgba(255, 215, 0, 0.3);
    text-shadow: 0 0 10px var(--lol-gold);
    transform: scale(1.05);

    &::after {
      content: '';
      position: absolute;
      top: 0;
      left: 0;
      right: 0;
      bottom: 0;
      border: 1px solid var(--lol-gold);
      border-radius: var(--radius-md);
      animation: ${activePulse} 2s ease-in-out infinite;
    }
  `}
`;

// ============================================================================
// CONTENT
// ============================================================================

export const Content = styled.main`
  flex: 1;
  padding: var(--spacing-xl);
  overflow-y: auto;
  overflow-x: hidden;
  max-height: calc(100vh - 120px);
`;

export const ViewContainer = styled.div`
  max-width: 1200px;
  margin: 0 auto;

  h2 {
    font-size: 24px;
    font-weight: 600;
    margin-bottom: var(--spacing-lg);
    color: var(--primary-gold);
    display: flex;
    align-items: center;
    gap: var(--spacing-sm);
    font-family: var(--font-primary);
  }
`;
