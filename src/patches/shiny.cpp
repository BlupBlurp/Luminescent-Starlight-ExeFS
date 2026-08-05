#include "Pml/PokePara/InitialSpec.hpp"
#include "ItemWork.hpp"

#include "il2cpp-api.h"
#include "util.hpp"

const int32_t SHINY_CHARM_ID = 0x278;

// Main NSO addresses where shiny roll values are stored as MOVZ instructions.
// These are in dead code after the unconditional branch at 0x020521d0
// (see patches/shiny.slpatch). The exefs editor patches the immediates
// directly in the IPS file — no subsdk1 modification needed.
const uint32_t SHINY_BASE_ROLLS_ADDR  = 0x020521d4;
const uint32_t SHINY_CHARM_BONUS_ADDR = 0x020521d8;

extern void* System_UInt16_array_TypeInfo;

// Read a u8 value from a MOVZ Wd, #imm16 instruction in the main NSO.
static uint8_t ReadShinyValue(uint32_t addr) {
    uint32_t instr = *(volatile uint32_t *)addr;
    return (uint8_t)((instr >> 5) & 0xFFFF);
}

uint8_t ShinyRolls() {
    uint8_t rolls = ReadShinyValue(SHINY_BASE_ROLLS_ADDR);

    Dpr::Item::ItemInfo_o * item = ItemWork::GetItemInfo(SHINY_CHARM_ID, nullptr);
    if (item != nullptr && item->get_count(nullptr) > 0)
    {
        rolls += ReadShinyValue(SHINY_CHARM_BONUS_ADDR);
    }

    return rolls;
}

void Shiny_InitialSpec_ctor(Pml::PokePara::InitialSpec_o* __this) {
    system_load_typeinfo((void *)0x53c4);

    __this->fields.id = 0xffffffffffffffff;
    __this->fields.personalRnd = 0xffffffffffffffff;
    __this->fields.rareRnd = 0x3ffffffff;
    __this->fields.monsno = 0x1ee;
    __this->fields.formno = 0;
    __this->fields.level = 1;
    __this->fields.sex = 0xff;
    __this->fields.seikaku = 0xffff;
    __this->fields.tokuseiIndex = 0xff;
    __this->fields.rareTryCount = ShinyRolls();
    __this->fields.randomSeed = 0;
    __this->fields.isRandomSeedEnable = '\0';
    __this->fields.weight = 0x100;
    __this->fields.height = 0x100;
    __this->fields.friendship = 0xffff;
    __this->fields.talentVNum = '\0';

    __this->fields.talentPower = (System_UInt16_array *)system_array_new(System_UInt16_array_TypeInfo, 6);
    for (int i=0; i<6; i++) {
        __this->fields.talentPower->m_Items[i] = 0xFFFF;
    }
}
