(() => {
  const data = document.getElementById('review-company-options');
  if (!data) return;
  const options = JSON.parse(data.textContent);
  const requester = document.getElementById('id_requester');
  const ticket = document.getElementById('id_ticket');
  const company = document.getElementById('id_company');
  const entity = document.getElementById('id_entity');
  const companyChoices = () => options[requester.value]?.companies || [];
  const selectedCompany = () => companyChoices().find(choice => String(choice.id) === company.value);
  const updateState = () => {
    company.disabled = entity.disabled = Boolean(ticket.value);
    company.required = !company.disabled;
    entity.required = !company.disabled;
  };
  const updateEntities = (selected = '') => {
    const selectedCompanyData = selectedCompany();
    const choices = selectedCompanyData?.entities || [];
    entity.replaceChildren(...(choices.length ? [] : [new Option('Select a group first', '')]));
    choices.forEach(choice => entity.add(new Option(choice.name, String(choice.id))));
    entity.value = choices.some(choice => String(choice.id) === selected)
      ? selected : String(choices.find(item => item.parent)?.id ?? '');
    updateState();
  };
  const updateCompanies = (selected = '', selectedEntity = '') => {
    const choices = companyChoices();
    company.replaceChildren(new Option('Select a group', ''));
    choices.forEach(choice => company.add(new Option(choice.name, String(choice.id))));
    const defaultCompany = String(options[requester.value]?.default_company || '');
    company.value = choices.some(choice => String(choice.id) === selected) ? selected : defaultCompany;
    updateEntities(selectedEntity);
  };
  requester.addEventListener('change', () => updateCompanies());
  company.addEventListener('change', () => updateEntities());
  ticket.addEventListener('change', updateState);
  updateCompanies(company.value, entity.value);
})();
