import { api } from './api.js';

export const superAdminService = {
  createGlobalUser(user, token) {
    return api.post('super-admin/users', user, { token });
  },
  getDashboard(window, token, options = {}) {
    const params = new URLSearchParams({ window });
    return api.get(`super-admin/dashboard?${params.toString()}`, { ...options, token });
  },
  listGlobalUsers(token, { page = 1, size = 20, search, role, isActive, ...options } = {}) {
    const params = new URLSearchParams({ page: String(page), size: String(size) });
    if (search) params.set('search', search);
    if (role) params.set('role', role);
    if (isActive !== undefined && isActive !== '') params.set('is_active', isActive);
    return api.get(`super-admin/users?${params.toString()}`, { ...options, token });
  },
  setGlobalUserRole(userId, role, token) {
    return api.patch(`super-admin/users/${userId}/role`, { role }, { token });
  },
  setGlobalUserActive(userId, isActive, token) {
    return api.patch(`super-admin/users/${userId}/status`, { is_active: isActive }, { token });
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
