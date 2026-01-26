// Lane Selector Styles
// Migrated from lane-selector.scss

import styled, { css, keyframes } from 'styled-components';

const fadeIn = keyframes`
  from { opacity: 0; }
  to { opacity: 1; }
`;

const slideIn = keyframes`
  from { transform: translateY(-20px); opacity: 0; }
  to { transform: translateY(0); opacity: 1; }
`;

export const Overlay = styled.div<{ $visible: boolean }>`
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.85);
  backdrop-filter: blur(5px);
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  animation: ${fadeIn} 0.2s ease-out;
  padding: var(--spacing-md);
`;

export const Modal = styled.div`
  background: var(--bg-card);
  border: 2px solid var(--primary-gold);
  border-radius: var(--radius-lg);
  width: 100%;
  max-width: 800px;
  max-height: 90vh;
  overflow-y: auto;
  box-shadow: 0 0 30px rgba(200, 155, 60, 0.2);
  display: flex;
  flex-direction: column;
  animation: ${slideIn} 0.3s ease-out;
`;

export const Header = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--spacing-lg);
  border-bottom: 1px solid var(--border-primary);
  background: var(--bg-secondary);

  h3 {
    margin: 0;
    color: var(--primary-gold);
    font-size: 1.25rem;
    display: flex;
    align-items: center;
    gap: var(--spacing-sm);
  }
`;

export const CloseButton = styled.button`
  background: none;
  border: none;
  color: var(--text-secondary);
  font-size: 1.5rem;
  cursor: pointer;
  padding: var(--spacing-xs);
  line-height: 1;
  transition: color 0.2s;

  &:hover {
    color: var(--text-primary);
  }
`;

export const Content = styled.div`
  padding: var(--spacing-xl);
  display: flex;
  flex-direction: column;
  gap: var(--spacing-xl);
  overflow-y: auto;
`;

export const SelectionSection = styled.div`
  h4 {
    color: var(--text-secondary);
    font-size: 0.875rem;
    margin-bottom: var(--spacing-md);
    text-transform: uppercase;
    letter-spacing: 1px;
  }
`;

export const LaneGrid = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: var(--spacing-md);
`;

interface LaneButtonProps {
    $selected?: boolean;
    $disabled?: boolean;
}

export const LaneButton = styled.button<LaneButtonProps>`
  background: var(--bg-tertiary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-md);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--spacing-sm);
  cursor: pointer;
  transition: all 0.2s ease;
  min-height: 120px;
  text-align: center;

  &:hover:not(:disabled) {
    border-color: var(--primary-gold);
    background: rgba(200, 155, 60, 0.1);
    transform: translateY(-2px);
  }

  ${({ $selected }) => $selected && css`
    border-color: var(--primary-gold);
    background: rgba(200, 155, 60, 0.2);
    box-shadow: 0 0 15px rgba(200, 155, 60, 0.2);

    &:hover {
      background: rgba(200, 155, 60, 0.25);
    }
  `}

  ${({ $disabled }) => $disabled && css`
    opacity: 0.5;
    cursor: not-allowed;
    filter: grayscale(1);

    &:hover {
      transform: none;
      border-color: var(--border-primary);
    }
  `}
`;

export const LaneIcon = styled.span`
  font-size: 2rem;
`;

export const LaneName = styled.span`
  font-weight: 700;
  color: var(--text-primary);
`;

export const LaneDesc = styled.span`
  font-size: 0.75rem;
  color: var(--text-secondary);
`;

export const SelectionSummary = styled.div`
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: var(--radius-md);
  padding: var(--spacing-lg);
  margin-top: var(--spacing-md);

  h4 {
    margin: 0 0 var(--spacing-md) 0;
    color: var(--primary-gold);
  }
`;

export const SummaryItem = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);
  margin-bottom: var(--spacing-xs);
  font-size: 1rem;
  color: var(--text-primary);

  strong {
    color: var(--text-secondary);
    min-width: 100px;
  }
`;

export const WarningMessage = styled.div`
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
  background: rgba(255, 68, 68, 0.1);
  border: 1px solid var(--error);
  border-radius: var(--radius-md);
  padding: var(--spacing-md);
  color: var(--error);
`;

export const Footer = styled.div`
  padding: var(--spacing-lg);
  border-top: 1px solid var(--border-primary);
  background: var(--bg-secondary);
  display: flex;
  justify-content: flex-end;
  gap: var(--spacing-md);
`;

export const Button = styled.button<{ $variant?: 'primary' | 'secondary' }>`
  padding: var(--spacing-md) var(--spacing-xl);
  font-size: 1rem;
  font-weight: 600;
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all 0.2s;
  display: flex;
  align-items: center;
  gap: var(--spacing-sm);

  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }

  ${({ $variant }) => $variant === 'primary' ? css`
    background: var(--gradient-primary);
    color: white;
    border: 1px solid var(--primary-gold);

    &:hover:not(:disabled) {
      filter: brightness(1.1);
      box-shadow: 0 0 15px rgba(200, 155, 60, 0.3);
    }
  ` : css`
    background: transparent;
    color: var(--text-secondary);
    border: 1px solid var(--border-primary);

    &:hover:not(:disabled) {
      color: var(--text-primary);
      border-color: var(--text-primary);
      background: var(--bg-tertiary);
    }
  `}
`;
