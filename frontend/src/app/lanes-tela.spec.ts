import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { LaneSelectorComponent } from './components/lane-selector/lane-selector';
import { MatchFoundComponent } from './components/match-found/match-found';
import { DiscordIntegrationService } from './services/discord-integration.service';

// Lanes na tela (E331 e selo calculado só no servidor)
describe('Lanes na tela', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    spyOn(TestBed.inject(DiscordIntegrationService), 'getDiscordUsersOnline').and.returnValue([]);
  });

  const marcados = (fixture: any) =>
    Array.from<Element>(fixture.nativeElement.querySelectorAll('.selection-section'))
      .map((secao) => secao.querySelector('.lane-button.selected .lane-name')?.textContent?.trim() ?? '');

  it('E331: a preferência que volta do servidor como adc marca o botão Atirador', () => {
    const fixture = TestBed.createComponent(LaneSelectorComponent);
    fixture.componentRef.setInput('currentPreferences', { primaryLane: 'adc', secondaryLane: 'mid' });
    fixture.componentRef.setInput('isVisible', true);
    fixture.detectChanges();

    expect(marcados(fixture)).toEqual(['Atirador', 'Meio']);
    const naSegunda = fixture.nativeElement.querySelectorAll('.selection-section')[1];
    const atirador = Array.from<HTMLButtonElement>(naSegunda.querySelectorAll('button'))
      .find((b) => b.textContent!.includes('Atirador'))!;
    expect(atirador.disabled).toBeTrue(); // não dá para escolher Atirador nas duas
    fixture.destroy();
  });

  it('E331: preferência que chega depois, com o seletor fechado, aparece marcada ao abrir', () => {
    const fixture = TestBed.createComponent(LaneSelectorComponent);
    fixture.detectChanges();
    fixture.componentRef.setInput('currentPreferences', { primaryLane: 'support', secondaryLane: 'adc' });
    fixture.detectChanges();
    fixture.componentRef.setInput('isVisible', true);
    fixture.detectChanges();

    expect(marcados(fixture)).toEqual(['Suporte', 'Atirador']);
    fixture.destroy();
  });

  it('a fila atualizando com o seletor aberto não desfaz o que a pessoa está escolhendo', () => {
    const fixture = TestBed.createComponent(LaneSelectorComponent);
    fixture.componentRef.setInput('currentPreferences', { primaryLane: 'top', secondaryLane: 'mid' });
    fixture.componentRef.setInput('isVisible', true);
    fixture.detectChanges();
    fixture.componentInstance.selectPrimaryLane('jungle');
    fixture.componentRef.setInput('currentPreferences', { primaryLane: 'top', secondaryLane: 'mid' });
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedPrimary).toBe('jungle');
    fixture.destroy();
  });

  it('o selo da partida encontrada é o que o servidor mandou', () => {
    const tela = TestBed.createComponent(MatchFoundComponent).componentInstance;
    const qualquer: any = { summonerName: 'Ana#BR1', assignedLane: 'bot', primaryLane: 'fill',
      secondaryLane: 'fill', laneBadge: 'primary' };
    expect(tela.getLaneBadgeType(qualquer)).toBe('primary');
    expect(tela.getLaneBadgeType({ ...qualquer, laneBadge: undefined })).toBeNull();
  });
});
