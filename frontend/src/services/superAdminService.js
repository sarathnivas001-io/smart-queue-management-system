import { api } from './api.js';

export const superAdminService = {
  getDashboard(window, token, options = {}) {
    const params = new URLSearchParams({ window });
    return api.get(`super-admin/dashboard?${params.toString()}`, { ...options, token });
  },
  listCanteenAdministrators(canteenId, token, { page = 1, size = 20, ...options } = {}) {
    return api.get(`super-admin/canteens/${canteenId}/administrators?page=${page}&size=${size}`, { ...options, token });
  },
  assignCanteenAdministrator(canteenId, userId, token) {
    return api.post(`super-admin/canteens/${canteenId}/administrators`, { user_id: userId }, { token });
  },
  setCanteenAdministratorActive(canteenId, assignmentId, isActive, token) {
    return api.patch(`super-admin/canteens/${canteenId}/administrators/${assignmentId}`, { is_active: isActive }, { token });
  },
};
