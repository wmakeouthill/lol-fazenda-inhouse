import styled from 'styled-components';

export const ModalOverlay = styled.div`
  position: fixed;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  background: rgba(0, 0, 0, 0.7);
  backdrop-filter: blur(5px);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 1000;
`;

export const ModalContainer = styled.div`
  background: linear-gradient(135deg, var(--bg-secondary) 0%, var(--bg-primary) 100%);
  border: 2px solid #463714;
  border-radius: 8px;
  width: 90%;
  max-width: 500px;
  max-height: 90vh;
  overflow-y: auto;
  box-shadow: 0 0 20px rgba(0, 0, 0, 0.5);
  animation: fadeIn 0.3s ease-out;

  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(-20px); }
    to { opacity: 1; transform: translateY(0); }
  }
`;

export const ModalHeader = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 1rem;
  border-bottom: 1px solid #463714;
  background: rgba(0, 0, 0, 0.2);

  h2 {
    color: var(--primary-gold);
    margin: 0;
    font-size: 1.25rem;
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
`;

export const CloseButton = styled.button`
  background: none;
  border: none;
  color: var(--text-secondary);
  font-size: 1.5rem;
  cursor: pointer;
  padding: 0;
  line-height: 1;
  transition: color 0.2s;

  &:hover {
    color: var(--primary-gold);
  }
`;

export const ModalBody = styled.div`
  padding: 1.5rem;
  display: flex;
  flex-direction: column;
  gap: 1.5rem;
`;

export const FormGroup = styled.div`
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
`;

export const Label = styled.label`
  color: var(--primary-gold);
  font-weight: bold;
  font-size: 0.9rem;
`;

export const Input = styled.input`
  width: 100%;
  padding: 12px;
  background: rgba(15, 20, 25, 0.8);
  border: 1px solid #463714;
  border-radius: 4px;
  color: var(--text-primary);
  font-size: 1rem;
  transition: border-color 0.3s;

  &:focus {
    border-color: var(--primary-gold);
    outline: none;
  }

  &:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
`;

export const Select = styled.select`
  width: 100%;
  padding: 12px;
  background: rgba(15, 20, 25, 0.8);
  border: 1px solid #463714;
  border-radius: 4px;
  color: var(--text-primary);
  font-size: 1rem;
  cursor: pointer;

  &:focus {
    border-color: var(--primary-gold);
    outline: none;
  }

  &:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
`;

export const HelpText = styled.small`
  color: var(--text-secondary);
  font-size: 0.8rem;
`;

export const Alert = styled.div<{ $type: 'success' | 'error' }>`
  padding: 1rem;
  border-radius: 4px;
  font-size: 0.9rem;
  background: ${props => props.$type === 'success' ? 'rgba(76, 175, 80, 0.1)' : 'rgba(244, 67, 54, 0.1)'};
  border: 1px solid ${props => props.$type === 'success' ? '#4caf50' : '#f44336'};
  color: ${props => props.$type === 'success' ? '#4caf50' : '#f44336'};
  display: flex;
  align-items: center;
  gap: 0.5rem;
  animation: slideIn 0.3s ease-out;
  
  @keyframes slideIn {
    from { opacity: 0; transform: translateY(-5px); }
    to { opacity: 1; transform: translateY(0); }
  }
`;

export const ModalFooter = styled.div`
  padding: 1rem;
  border-top: 1px solid #463714;
  background: rgba(0, 0, 0, 0.2);
  display: flex;
  justify-content: flex-end;
  gap: 1rem;
`;

export const Button = styled.button<{ $variant?: 'primary' | 'secondary' }>`
  padding: 10px 20px;
  border: none;
  border-radius: 4px;
  font-weight: bold;
  cursor: pointer;
  transition: all 0.2s;
  
  ${props => props.$variant === 'primary' ? `
    background: linear-gradient(135deg, var(--primary-gold) 0%, #f0e6d2 100%);
    color: #0f1419;
    
    &:hover:not(:disabled) { 
      filter: brightness(1.1); 
      transform: translateY(-1px);
    }
  ` : `
    background: transparent;
    border: 1px solid var(--text-secondary);
    color: var(--text-secondary);
    
    &:hover:not(:disabled) { 
      border-color: var(--text-primary);
      color: var(--text-primary);
    }
  `}

  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
    filter: none;
  }
`;

export const CustomListGrid = styled.div`
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 1rem;
  max-height: 200px;
  overflow-y: auto;
  padding: 0.5rem;
  border: 1px solid #463714;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.2);
`;

export const ListItem = styled.div<{ $selected?: boolean }>`
  padding: 1rem;
  border: 1px solid ${props => props.$selected ? 'var(--primary-gold)' : 'transparent'};
  background: ${props => props.$selected ? 'rgba(200, 155, 60, 0.1)' : 'rgba(255, 255, 255, 0.05)'};
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.2s;

  &:hover {
    background: rgba(200, 155, 60, 0.1);
  }

  .title {
    color: var(--primary-gold);
    font-weight: bold;
    margin-bottom: 0.25rem;
  }

  .desc {
    font-size: 0.8rem;
    color: var(--text-secondary);
  }
  
  .bonus {
    margin-top: 0.5rem;
    font-size: 0.8rem;
    color: #4caf50;
  }
`;

export const PreviewBox = styled.div`
  background: rgba(0, 0, 0, 0.3);
  border: 1px dashed var(--text-secondary);
  border-radius: 4px;
  padding: 1rem;
  margin-top: 1rem;
`;

export const PreviewHeader = styled.div`
  color: var(--text-primary);
  font-weight: bold;
  margin-bottom: 0.5rem;
  border-bottom: 1px solid rgba(255,255,255,0.1);
  padding-bottom: 0.5rem;
`;

export const PreviewItem = styled.div`
  display: flex;
  justify-content: space-between;
  margin-bottom: 0.25rem;
  font-size: 0.9rem;
  
  span:first-child {
    color: var(--text-secondary);
  }
  
  span:last-child {
    color: var(--primary-gold);
    font-weight: bold;
  }
`;
