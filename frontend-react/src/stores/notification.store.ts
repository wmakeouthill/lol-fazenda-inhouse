// Notification Store - Global notification state
// Migrated from Angular GlobalNotificationService

import { create } from 'zustand';
import type { Notification } from '@/shared/types';

interface NotificationState {
    // State
    notifications: Notification[];
    maxNotifications: number;

    // Actions
    addNotification: (notification: Omit<Notification, 'id' | 'timestamp'>) => string;
    removeNotification: (id: string) => void;
    markAsRead: (id: string) => void;
    markAllAsRead: () => void;
    clearAll: () => void;

    // Convenience methods
    success: (title: string, message: string) => string;
    error: (title: string, message: string) => string;
    warning: (title: string, message: string) => string;
    info: (title: string, message: string) => string;
}

const DEFAULT_AUTO_HIDE_TIMEOUT = 5000;

export const useNotificationStore = create<NotificationState>((set, get) => ({
    notifications: [],
    maxNotifications: 5,

    addNotification: (notification) => {
        const id = crypto.randomUUID();
        const newNotification: Notification = {
            ...notification,
            id,
            timestamp: new Date(),
            isRead: false,
            isVisible: true,
            isHiding: false,
            autoHideTimeout: notification.autoHideTimeout ?? DEFAULT_AUTO_HIDE_TIMEOUT,
        };

        set((state) => {
            // Limitar número de notificações
            const notifications = [newNotification, ...state.notifications]
                .slice(0, state.maxNotifications);
            return { notifications };
        });

        // Auto-hide após timeout
        if (newNotification.autoHideTimeout && newNotification.autoHideTimeout > 0) {
            setTimeout(() => {
                get().removeNotification(id);
            }, newNotification.autoHideTimeout);
        }

        return id;
    },

    removeNotification: (id) => {
        // Primeiro marca como hiding para animação
        set((state) => ({
            notifications: state.notifications.map((n) =>
                n.id === id ? { ...n, isHiding: true } : n
            ),
        }));

        // Remove após animação
        setTimeout(() => {
            set((state) => ({
                notifications: state.notifications.filter((n) => n.id !== id),
            }));
        }, 300);
    },

    markAsRead: (id) => {
        set((state) => ({
            notifications: state.notifications.map((n) =>
                n.id === id ? { ...n, isRead: true } : n
            ),
        }));
    },

    markAllAsRead: () => {
        set((state) => ({
            notifications: state.notifications.map((n) => ({ ...n, isRead: true })),
        }));
    },

    clearAll: () => set({ notifications: [] }),

    // Convenience methods
    success: (title, message) => {
        return get().addNotification({ type: 'success', title, message });
    },

    error: (title, message) => {
        return get().addNotification({
            type: 'error',
            title,
            message,
            autoHideTimeout: 8000, // Errors stay longer
        });
    },

    warning: (title, message) => {
        return get().addNotification({ type: 'warning', title, message });
    },

    info: (title, message) => {
        return get().addNotification({ type: 'info', title, message });
    },
}));

// Selectors
export const selectNotifications = (state: NotificationState) => state.notifications;
export const selectVisibleNotifications = (state: NotificationState) =>
    state.notifications.filter((n) => n.isVisible);
export const selectUnreadCount = (state: NotificationState) =>
    state.notifications.filter((n) => !n.isRead).length;
