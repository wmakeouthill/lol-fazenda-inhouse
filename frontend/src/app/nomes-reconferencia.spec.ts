import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { App } from './app';
import { GameInProgressComponent } from './components/game-in-progress/game-in-progress';
import { WinnerConfirmationModalComponent } from './components/winner-confirmation-modal/winner-confirmation-modal.component';
import { MatchHistoryComponent } from './components/match-history/match-history';
import { ApiService } from './services/api';
import { BotService } from './services/bot.service';

// o mesmo nome escrito com o acento composto (NFD) e sem os espaços de fora
const salvo = 'Joa\u0303o Silva#BR1';
const lido = 'joão silva#br1';

describe('Nomes comparados pela mesma regra em toda a tela (E275)', () => {
  beforeEach(() => TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  }));

  it('bot.service', () => {
    const servico = TestBed.inject(BotService);

    expect(servico.comparePlayerWithId({ summonerName: salvo }, lido)).toBeTrue();
  });

  it('voto de quem está no jogo', () => {
    const jogo = TestBed.createComponent(GameInProgressComponent);
    const jogador: any = { summonerName: salvo };
    jogo.componentRef.setInput('gameData', { matchId: 7, team1: [jogador], team2: [] });

    (jogo.componentInstance as any).handleVoteProgress({ votedPlayers: [lido] });

    expect(jogador.voteStatus).toBe('voted');
  });

  it('votos na janela do vencedor', () => {
    const janela = TestBed.createComponent(WinnerConfirmationModalComponent);
    janela.componentRef.setInput('currentPlayers', [{ summonerName: salvo }]);
    const componente = janela.componentInstance as any;

    componente.updatePlayerVoteStatuses([lido]);

    expect(componente.playerVoteStatuses().get(salvo).voteStatus).toBe('voted');
    janela.componentRef.setInput('currentPlayer', { summonerName: 'Joa\u0303o Silva', tagLine: 'BR1' });
    expect(componente.isPlayerInOurMatch({ summonerName: lido })).toBeTrue();
  });

  it('histórico', () => {
    const historico = TestBed.createComponent(MatchHistoryComponent).componentInstance as any;
    historico.player = { summonerName: 'Joa\u0303o Silva', tagLine: 'BR1' };

    expect(historico.isCurrentPlayer(lido)).toBeTrue();
  });

  it('a consulta de administrador leva o nome como ele é: quem compara é o servidor', () => {
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    const status = spyOn(TestBed.inject(ApiService), 'checkSpecialUserStatus').and.returnValue(of(true));
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = { gameName: 'Joa\u0303o Silva', tagLine: 'BR1' };

    app.isSpecialUser();

    expect(status).toHaveBeenCalledWith('Joa\u0303o Silva#BR1');
  });
});
