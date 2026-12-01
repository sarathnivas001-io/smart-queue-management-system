import { api } from './api.js';

export const superAdminService = {
  getDashboard(window, token, options = {}) {
    const params = new URLSearchParams({ window });
    return api.get(`super-admin/dashboard?${params.toString()}`, { ...options, token });
  },
};
