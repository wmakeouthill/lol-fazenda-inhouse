import styled, { css } from 'styled-components';

export const Container = styled.div`
  max-width: 800px;
  margin: 0 auto;
  padding: 20px;
  animation: fadeIn 0.3s ease-in;
`;

export const Header = styled.h2`
  text-align: center;
  color: var(--primary-gold);
  margin-bottom: 2rem;
  font-size: 2rem;
  text-shadow: 0 2px 4px rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 1rem;
`;

export const SettingsGrid = styled.div`
  display: grid;
  gap: 2rem;
  grid-template-columns: 1fr;
`;

export const Card = styled.div`
  background: linear-gradient(135deg, var(--bg-secondary) 0%, var(--bg-primary) 100%);
  border: 2px solid #463714;
  border-radius: 12px;
  padding: 1.5rem;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.4);
  transition: transform 0.2s, box-shadow 0.2s;

  &:hover {
    transform: translateY(-2px);
    box-shadow: 0 12px 40px rgba(0, 0, 0, 0.5);
    border-color: var(--primary-gold);
  }
`;

export const CardHeader = styled.div`
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 1rem;

  span {
    font-size: 1.5rem;
  }

  h3 {
    color: var(--primary-gold);
    margin: 0;
    font-size: 1.25rem;
  }
`;

export const CardDescription = styled.p`
  color: var(--text-secondary); /* #cdbe91 approximation */
  margin-bottom: 1.5rem;
  line-height: 1.5;
`;

export const FormGroup = styled.div`
  margin-bottom: 1rem;
`;

export const Label = styled.label`
  display: block;
  color: var(--primary-gold);
  font-weight: bold;
  margin-bottom: 0.5rem;
`;

export const Input = styled.input`
  width: 100%;
  padding: 12px;
  border: 2px solid #463714;
  border-radius: 8px;
  background: rgba(15, 20, 25, 0.8);
  color: var(--text-secondary);
  font-size: 1rem;
  transition: border-color 0.3s ease;

  &:focus {
    border-color: var(--primary-gold);
    outline: none;
  }
`;

export const Select = styled.select`
  width: 100%;
  padding: 12px;
  border: 2px solid #463714;
  border-radius: 8px;
  background: rgba(15, 20, 25, 0.8);
  color: var(--text-secondary);
  font-size: 1rem;
  cursor: pointer;
  transition: border-color 0.3s ease;

  &:focus {
    border-color: var(--primary-gold);
    outline: none;
  }
`;

export const ActionButton = styled.button<{ $variant?: 'primary' | 'danger' | 'discord' | 'secondary' }>`
  background: linear-gradient(135deg, var(--primary-gold) 0%, #f0e6d2 100%);
  color: #0f1419;
  border: none;
  padding: 12px 24px;
  border-radius: 8px;
  font-weight: bold;
  cursor: pointer;
  transition: all 0.3s ease;
  box-shadow: 0 4px 12px rgba(200, 155, 60, 0.3);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  font-size: 1rem;
  width: 100%; /* Default fully width on mobile, auto on others if needed */

  &:hover {
    filter: brightness(1.1);
    transform: translateY(-1px);
  }

  &:active {
    transform: translateY(0);
  }

  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
    filter: grayscale(1);
  }

  /* Variants */
  ${props => props.$variant === 'discord' && css`
    background: linear-gradient(135deg, #5865f2 0%, #7289da 100%);
    color: #ffffff;
    box-shadow: 0 4px 12px rgba(88, 101, 242, 0.3);
  `}

  ${props => props.$variant === 'danger' && css`
    background: linear-gradient(135deg, #3c3c41 0%, #ff4444 20%);
    color: white;
    box-shadow: 0 4px 12px rgba(60, 60, 65, 0.3);
  `}

  ${props => props.$variant === 'secondary' && css`
     background: linear-gradient(135deg, #2196f3 0%, #64b5f6 100%);
     color: #0f1419;
     box-shadow: 0 4px 12px rgba(33, 150, 243, 0.3);
  `}
`;

export const PlayerProfileCard = styled.div`
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1rem;
  background: rgba(200, 155, 60, 0.1);
  border: 1px solid rgba(200, 155, 60, 0.3);
  border-radius: 8px;
  margin-bottom: 1.5rem;
`;

export const ProfileImage = styled.img`
  width: 60px;
  height: 60px;
  border-radius: 50%;
  border: 2px solid var(--primary-gold);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.3);
`;

export const PlayerInfo = styled.div`
  flex: 1;

  h4 {
    color: var(--text-primary);
    margin: 0 0 0.5rem 0;
    font-size: 1.1rem;
  }

  p {
    color: var(--text-secondary);
    margin: 0 0 0.25rem 0;
    font-size: 0.9rem;
  }

  .mmr {
    color: var(--primary-gold);
    font-weight: bold;
  }
`;

export const ButtonGroup = styled.div`
  display: flex;
  gap: 1rem;
  flex-wrap: wrap;
`;

export const StatusBox = styled.div`
  margin-top: 1rem;
  padding: 1rem;
  background: rgba(0, 150, 136, 0.1);
  border: 1px solid rgba(0, 150, 136, 0.3);
  border-radius: 8px;

  p {
    color: #4caf50;
    margin: 0 0 0.5rem 0;
    font-weight: bold;
  }
`;

export const SmallText = styled.small`
  display: block;
  color: #a09b8c;
  font-size: 0.8rem;
  margin-top: 0.5rem;

  a {
    color: var(--primary-gold);
    text-decoration: none;

    &:hover {
      text-decoration: underline;
    }
  }
`;
