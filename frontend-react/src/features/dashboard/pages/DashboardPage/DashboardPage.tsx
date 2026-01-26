// Dashboard Page
// Wrapper component that connects stores to the presentation component

import { useAuthStore } from '@/stores/auth.store';
import { useQueueStore } from '@/stores/queue.store';
import { Dashboard } from '../../components';
import { api } from '@/shared/services/api'; // For queue joining logic

interface DashboardPageProps {
    onNavigate: (view: 'dashboard' | 'queue' | 'history' | 'leaderboard' | 'settings') => void;
}

export function DashboardPage({ onNavigate }: DashboardPageProps) {
    const { currentPlayer } = useAuthStore();
    const { queueStatus } = useQueueStore();

    // Handlers mapping
    const handleJoinQueue = () => {
        // In Angular this called onJoinQueue -> joinQueue.emit() -> App.onJoinQueue()
        // App.onJoinQueue() -> ApiService.joinQueue()
        // We can either pass the action up or handle it here.
        // Handling here makes more sense for "Smart Container" pattern.
        onNavigate('queue');
    };

    const handleViewHistory = () => {
        onNavigate('history');
    };

    const handleOpenSettings = () => {
        onNavigate('settings');
    };

    return (
        <Dashboard
            player={currentPlayer}
            queueStatus={queueStatus || {
                playersInQueue: 0,
                averageWaitTime: 0,
                estimatedMatchTime: 0,
                isActive: false
            }}
            onJoinQueue={handleJoinQueue}
            onViewHistory={handleViewHistory}
            onOpenSettings={handleOpenSettings}
        />
    );
}
