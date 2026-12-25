import { Component, Input, Output, EventEmitter, OnInit, OnChanges, SimpleChanges, OnDestroy } from '@angular/core';
import { ModalKeysDirective } from '../../utils/modal-keys';
import { CommonModule } from '@angular/common';
import { Lane, QueuePreferences } from '../../interfaces';
import { sameName } from '../../utils/names';
import { DiscordIntegrationService } from '../../services/discord-integration.service';
import { CurrentSummonerService } from '../../services/current-summoner.service';

@Component({
  selector: 'app-lane-selector',
  standalone: true,
  imports: [CommonModule, ModalKeysDirective],
  templateUrl: './lane-selector.html',
  styleUrl: './lane-selector.scss'
})
export class LaneSelectorComponent implements OnInit, OnChanges, OnDestroy {
  @Input() isVisible = false;
  @Input() currentPreferences: QueuePreferences = {
    primaryLane: '',
    secondaryLane: ''
  };
  @Input() currentSummonerName = '';
  @Input() discordConnected = false;

  @Output() close = new EventEmitter<void>();
  @Output() confirm = new EventEmitter<QueuePreferences>();

  lanes: Lane[] = [
    {
      id: 'top',
      name: 'Topo',
      icon: '🛡️',
      description: 'Tanques e Lutadores'
    },
    {
      id: 'jungle',
      name: 'Selva',
      icon: '🌲',
      description: 'Controle de Objetivos'
    },
    {
      id: 'mid',
      name: 'Meio',
      icon: '⚡',
      description: 'Magos e Assassinos'
    },
    {
      id: 'bot',
      name: 'Atirador',
      icon: '🏹',
      description: 'Dano Sustentado'
    },
    {
      id: 'support',
      name: 'Suporte',
      icon: '🛡️',
      description: 'Proteção e Utilidade'
    }
  ];

  selectedPrimary = '';
  selectedSecondary = '';
  isPlayerOnDiscord = false;
  /** Há gente na lista e nenhuma com esta conta: o que falta é o vínculo (E237). */
  missingLink = false;
  private discordSubscription: any;

  constructor(
    private readonly discordService: DiscordIntegrationService,
    private readonly currentSummonerService: CurrentSummonerService
  ) { }

  ngOnInit() {
    console.log('🎯 [LaneSelector] Componente inicializado');
    console.log('🎯 [LaneSelector] Estado inicial:', {
      isVisible: this.isVisible,
      currentPreferences: this.currentPreferences,
      currentSummonerName: this.currentSummonerName
    });
    this.showPreferences();

    // Verificar se jogador está no Discord
    this.checkPlayerOnDiscord();

    // Subscribir para mudanças nos usuários Discord
    this.discordSubscription = this.discordService.onUsersUpdate().subscribe(() => {
      this.checkPlayerOnDiscord();
    });
  }

  ngOnChanges(changes: SimpleChanges) {
    // fechado ou abrindo: mostra o que o servidor tem; aberto, não desfaz a escolha em curso
    if (changes['isVisible'] || (changes['currentPreferences'] && !this.isVisible)) {
      this.showPreferences();
    }
    if (changes['isVisible']) {
      console.log('🎯 [LaneSelector] isVisible mudou:', {
        previousValue: changes['isVisible'].previousValue,
        currentValue: changes['isVisible'].currentValue,
        modalAberto: changes['isVisible'].currentValue
      });

      if (changes['isVisible'].currentValue === true) {
        console.log('🎯 [LaneSelector] MODAL DEVE ESTAR VISÍVEL AGORA!');
        // Verificar Discord quando modal abrir
        this.checkPlayerOnDiscord();
      }
    }
  }

  /** O servidor chama o atirador de `adc`; os botões, de `bot` (E331). */
  private showPreferences(): void {
    const { primaryLane, secondaryLane } = this.currentPreferences;
    if (!primaryLane) return;
    const button = (lane: string) => (lane === 'adc' ? 'bot' : lane);
    this.selectedPrimary = button(primaryLane);
    this.selectedSecondary = button(secondaryLane);
  }

  selectPrimaryLane(laneId: string) {
    this.selectedPrimary = laneId;
    // Se a lane secundária for igual à primária, limpar
    if (this.selectedSecondary === laneId) {
      this.selectedSecondary = '';
    }
  }

  selectSecondaryLane(laneId: string) {
    // Não permitir selecionar a mesma lane como secundária
    if (laneId !== this.selectedPrimary) {
      this.selectedSecondary = laneId;
    }
  }

  isValidSelection(): boolean {
    return this.selectedPrimary !== '' &&
      this.selectedSecondary !== '' &&
      (this.isPlayerOnDiscord || this.discordService.noBot());
  }

  /** O que falta para entrar na fila; vazio com o botão liberado (E318). */
  blockReason(): string {
    if (!this.isPlayerOnDiscord && !this.discordService.noBot()) {
      if (!this.discordConnected) return 'Discord desconectado. A entrada volta quando o Discord voltar.';
      return this.missingLink
        ? 'Sua conta não está vinculada ao Discord. Entre no canal de voz e clique em Vincular na sua linha.'
        : 'Sua conta não está no canal monitorado do Discord. Entre no canal para entrar na fila.';
    }
    return this.selectedPrimary && this.selectedSecondary ? '' : 'Escolha a lane primária e a secundária.';
  }

  checkPlayerOnDiscord(): void {
    const discordUsers = this.discordService.getDiscordUsersOnline();
    const currentName = this.currentSummonerName || this.currentSummonerService.getSummonerNameForHeader();

    if (!currentName) {
      this.isPlayerOnDiscord = false;
      this.missingLink = false;
      console.log('🎯 [LaneSelector] Sem summoner name disponível');
      return;
    }

    const mine = discordUsers.find(user =>
      // o nome pode vir em qualquer um destes campos
      [this.getLinkedNickname(user), user.summonerName, user.linkedDisplayName]
        .some(name => sameName(name, currentName))
    );
    // a lista traz também quem está vinculado fora do canal: a fila exige estar nele (D3)
    this.isPlayerOnDiscord = !!mine && mine.inChannel !== false;
    this.missingLink = !mine && discordUsers.length > 0;

    console.log('🎯 [LaneSelector] Verificação Discord:', {
      currentName,
      discordUsers: discordUsers.length,
      discordUsersSample: discordUsers.slice(0, 2).map(u => ({
        summonerName: u.summonerName,
        linkedNickname: this.getLinkedNickname(u),
        linkedDisplayName: u.linkedDisplayName
      })),
      isPlayerOnDiscord: this.isPlayerOnDiscord
    });
  }

  private getLinkedNickname(user: any): string {
    if (!user?.linkedNickname) {
      return '';
    }

    // Se for string (displayName direto), retornar
    if (typeof user.linkedNickname === 'string') {
      return user.linkedNickname;
    }

    // Se for objeto com {gameName, tagLine}, montar displayName
    if (typeof user.linkedNickname === 'object' &&
      user.linkedNickname.gameName &&
      user.linkedNickname.tagLine) {
      const tagLine = user.linkedNickname.tagLine.startsWith('#')
        ? user.linkedNickname.tagLine
        : `#${user.linkedNickname.tagLine}`;
      return `${user.linkedNickname.gameName}${tagLine}`;
    }

    // Verificar se tem linkedDisplayName (novo formato)
    if (user.linkedDisplayName && typeof user.linkedDisplayName === 'string') {
      return user.linkedDisplayName;
    }

    return '';
  }

  onConfirm() {
    if (this.isValidSelection()) {
      this.confirm.emit({
        primaryLane: this.selectedPrimary,
        secondaryLane: this.selectedSecondary
      });
    }
  }

  onClose() {
    console.log('🎯 [LaneSelector] Fechando modal...');
    this.close.emit();
  }

  ngOnDestroy() {
    console.log('🎯 [LaneSelector] Componente destruído');
    if (this.discordSubscription) {
      this.discordSubscription.unsubscribe();
    }
  }

  getLaneName(laneId: string): string {
    const lane = this.lanes.find(l => l.id === laneId);
    return lane ? lane.name : laneId;
  }

  getLaneIcon(laneId: string): string {
    const lane = this.lanes.find(l => l.id === laneId);
    return lane ? lane.icon : '❓';
  }
}
