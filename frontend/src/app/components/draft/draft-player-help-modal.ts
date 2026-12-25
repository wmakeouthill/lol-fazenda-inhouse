import { Component, Input, Output, EventEmitter, OnInit, OnChanges, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { ApiService } from '../../services/api';
import { ChampionService } from '../../services/champion.service';
import { ModalKeysDirective } from '../../utils/modal-keys';
import { DraftTurnBarComponent } from './draft-turn-bar';

interface ChampionDraftStats {
  championId: number;
  championName: string;
  gamesPlayed: number;
  wins: number;
  losses: number;
  winRate: number;
}

interface ChampionMastery {
  championId: number;
  championName: string;
  championLevel: number;
  championPoints: number;
  championPointsSinceLastLevel: number;
  championPointsUntilNextLevel: number;
}

interface ChampionRanked {
  championId: number;
  championName: string;
  gamesPlayed: number;
  wins: number;
  losses: number;
  winRate: number;
  tier: string;
}

interface PlayerChampionData {
  draftStats: ChampionDraftStats[];
  masteryChampions: ChampionMastery[];
  rankedChampions: ChampionRanked[];
}

@Component({
  selector: 'app-draft-player-help-modal',
  standalone: true,
  imports: [CommonModule, ModalKeysDirective, DraftTurnBarComponent],
  templateUrl: './draft-player-help-modal.html',
  styleUrls: ['./draft-player-help-modal.scss']
})
export class DraftPlayerHelpModalComponent implements OnInit, OnChanges {
  @Input() isVisible: boolean = false;
  @Input() playerName: string = '';
  @Input() playerSummonerName: string = '';
  @Input() myTurn = false;
  @Input() timeRemaining = 0;
  @Output() closed = new EventEmitter<void>();
  @Output() backToPick = new EventEmitter<void>();

  playerData: PlayerChampionData | null = null;
  loading: boolean = false;
  errorMessage: string = '';
  activeTab: 'draft' | 'mastery' | 'ranked' = 'draft';
  private request = 0;

  constructor(
    private readonly http: HttpClient,
    private readonly apiService: ApiService,
    private readonly championService: ChampionService
  ) { }

  ngOnInit(): void {
    console.log('🔵 [PlayerHelpModal] Component initialized');
  }

  ngOnChanges(changes: SimpleChanges): void {
    const opened = changes['isVisible'] || changes['playerSummonerName'];
    if (opened && this.isVisible && this.playerSummonerName) {
      this.loadPlayerData();
    }
  }

  async loadPlayerData(): Promise<void> {
    // E235: só a resposta do último pedido entra na janela
    const request = ++this.request;
    this.loading = true;
    this.errorMessage = '';
    this.playerData = null;

    try {
      // Garantir que o cache do Data Dragon está carregado antes de normalizar nomes/fotos
      if (!this.championService.isLoaded()) {
        await firstValueFrom(this.championService.preloadChampions());
      }

      console.log('📡 [PlayerHelpModal] Loading stats from database for:', this.playerSummonerName);

      const baseUrl = this.apiService.getBaseUrl();
      const response: any = await firstValueFrom(
        this.http.get(`${baseUrl}/player/stats/${encodeURIComponent(this.playerSummonerName)}`, {
          headers: this.apiService.getAuthenticatedHeaders()
        })
      );

      console.log('✅ [PlayerHelpModal] Stats loaded from database:', response);

      if (request !== this.request) return;

      if (!response.success) {
        throw new Error(response.error || 'Erro ao buscar dados');
      }

      this.playerData = {
        draftStats: this.parseJsonField(response.playerStatsDraft) || [],
        masteryChampions: this.parseJsonField(response.masteryChampions) || [],
        rankedChampions: this.parseJsonField(response.rankedChampions) || []
      };

      // ✅ Normalizar nomes de campeões usando ChampionService
      this.normalizeChampionNames();

      // Ordenar dados
      this.sortData();

    } catch (error: any) {
      console.error('❌ [PlayerHelpModal] Error loading data:', error);
      if (request !== this.request) return;
      // o texto do HttpClient é em inglês e traz o endereço do servidor (E247)
      this.errorMessage = error instanceof HttpErrorResponse
        ? error.error?.error || 'Não foi possível falar com o servidor. Tente de novo.'
        : error.message || 'Erro ao carregar dados do jogador';
    } finally {
      if (request === this.request) this.loading = false;
    }
  }

  private parseJsonField(field: any): any[] {
    if (!field) return [];
    if (typeof field === 'string') {
      try {
        return JSON.parse(field);
      } catch {
        return [];
      }
    }
    if (Array.isArray(field)) return field;
    return [];
  }

  private sortData(): void {
    if (!this.playerData) return;

    // Draft: ordenar por win rate (desc), depois por games played (desc)
    this.playerData.draftStats.sort((a, b) => {
      if (b.winRate !== a.winRate) return b.winRate - a.winRate;
      return b.gamesPlayed - a.gamesPlayed;
    });

    // Mastery: já vem ordenado por championPoints (desc)
    this.playerData.masteryChampions.sort((a, b) => b.championPoints - a.championPoints);

    // Ranked: ordenar por games played (desc)
    this.playerData.rankedChampions.sort((a, b) => b.gamesPlayed - a.gamesPlayed);
  }

  /**
   * Normaliza nomes e garante que todos os campeões têm o nome de exibição correto
   * do Data Dragon (igual ao que os outros componentes fazem).
   * O preload do cache deve ter ocorrido antes desta chamada.
   */
  private normalizeChampionNames(): void {
    if (!this.playerData) return;

    const resolve = (champ: { championId: number; championName: string }) => {
      if (champ.championId) {
        const resolved = this.championService.getChampionName(champ.championId);
        if (!resolved.startsWith('Champion ')) {
          champ.championName = resolved;
        }
      }
    };

    this.playerData.draftStats.forEach(resolve);
    this.playerData.masteryChampions.forEach(resolve);
    this.playerData.rankedChampions.forEach(resolve);
  }

  close(): void {
    console.log('🔵 [PlayerHelpModal] Closing modal');
    this.closed.emit();
  }

  setTab(tab: 'draft' | 'mastery' | 'ranked'): void {
    this.activeTab = tab;
  }

  getChampionImageUrl(championId: number): string {
    return this.championService.getChampionImageUrl(championId);
  }

  formatNumber(num: number): string {
    return num.toLocaleString('pt-BR');
  }

  formatWinRate(winRate: number): string {
    return `${winRate.toFixed(1)}%`;
  }

  getMasteryColor(level: number): string {
    if (level >= 7) return '#f59e0b'; // Laranja/Dourado
    if (level >= 5) return '#a855f7'; // Roxo
    if (level >= 4) return '#3b82f6'; // Azul
    return '#6b7280'; // Cinza
  }

  queueName(tier: string): string {
    return tier.includes('FLEX') ? 'Flex' : 'Solo/Duo';
  }

  getTierColor(tier: string): string {
    if (tier.includes('RANKED_SOLO')) return '#3b82f6';
    if (tier.includes('RANKED_FLEX')) return '#8b5cf6';
    return '#6b7280';
  }
}
