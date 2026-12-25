import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from '../../app';
import { ApiService } from '../../services/api';
import { DiscordIntegrationService } from '../../services/discord-integration.service';
import { MatchHistoryComponent } from '../match-history/match-history';
import { DashboardComponent } from './dashboard';

const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', summonerName: 'Ana#BR1' } as any;
const nada = of({ success: true, matches: [] });

describe('Conta sem partidas', () => {
  let api: ApiService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    api = TestBed.inject(ApiService);
    spyOn(api, 'getCustomMatches').and.returnValue(nada);
  });

  const painel = () => {
    const tela = TestBed.createComponent(DashboardComponent).componentInstance;
    tela.player = eu;
    tela.loadRecentMatches();
    return tela;
  };

  it('E288: o painel mostra a atividade vazia, nunca partidas de exemplo', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(nada);
    const tela = painel();
    expect(tela.recentMatches).toEqual([]);
    expect(tela.matchHistoryError).toBeNull();
  });

  it('E288: sem o LoL, diz que o histórico está indisponível e não inventa', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(throwError(() => new Error('LoL fechado')));
    const tela = painel();
    expect(tela.recentMatches).toEqual([]);
    expect(tela.matchHistoryError).toBe('Histórico indisponível no momento.');
  });

  it('E290: enquanto a conta é identificada, o painel não manda configurar os dados', () => {
    const fixture = TestBed.createComponent(DashboardComponent);
    const texto = () => (fixture.nativeElement as HTMLElement).textContent;
    fixture.componentRef.setInput('identifying', true);
    fixture.detectChanges();
    expect(texto()).toContain('Identificando sua conta');
    expect(texto()).not.toContain('Configure seus dados');

    fixture.componentRef.setInput('identifying', false);
    fixture.detectChanges();
    expect(texto()).toContain('Configure seus dados');
  });

  it('E290: antes da primeira resposta o Discord não é dado como desligado', () => {
    const vistos: boolean[] = [];
    TestBed.inject(DiscordIntegrationService).onConnectionChange().subscribe(v => vistos.push(v));
    expect(vistos).toEqual([]);
    expect((TestBed.createComponent(App).componentInstance as any).discordStatus.isConnected).toBeNull();
  });

  it('E289: histórico sem partidas é o estado vazio, não um erro', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(nada);
    const tela = TestBed.createComponent(MatchHistoryComponent).componentInstance;
    tela.player = eu;
    tela.loadCustomMatches();
    expect(tela.error).toBeNull();
    tela.loadRiotMatches();
    expect(tela.error).toBeNull();
  });
});
